#!/usr/bin/env python3
"""
excel_processor_local_v3.py — Procesador Local Infalible con GUI en PySide6.
- Traducción: Diccionario Local → Caché (multi-modelo) → DeepSeek API (con división automática) → MyMemory.
- OCR Excel: Motor 3:00 PM + respaldo multi-orientación (0°/90°/180°/270°) con enderezado y rescate estricto.
- PDF -> JPG Ligero + OCR Multi-Orientación (0° / 90° / 180° / 270°) por lotes en streaming:
  detecta la orientación real de cada página, endereza en una sola codificación JPEG y protege cruce entre clientes.
- Seguridad e Integridad ZIP: Sanitización compatible con backend, conversión/validación de magic bytes,
  deduplicación aislada por cliente/rol, límites 500 MB / 1500 MB y escritura atómica.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import html
import io
import json
import math
import os
os.environ["OMP_THREAD_LIMIT"] = "1"
import posixpath
import re
import shutil
import sys
import threading
import time
import zipfile
from collections import Counter
from typing import Any, Callable, Optional
from uuid import uuid4

import openpyxl

try:
    import pymupdf  # PyMuPDF
    _HAS_PYMUPDF = True
except ImportError:
    pymupdf = None
    _HAS_PYMUPDF = False

try:
    import requests
except ImportError:
    requests = None

try:
    from PySide6.QtCore import Qt, QThread, QTimer, Signal
    from PySide6.QtGui import QFont, QImage, QPixmap, QTextCursor
    from PySide6.QtWidgets import (
        QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame,
        QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox,
        QProgressBar, QPushButton, QSlider, QTextEdit, QVBoxLayout, QWidget,
    )
    _HAS_PYSIDE6 = True
except ImportError:
    _HAS_PYSIDE6 = False

try:
    import cv2
    import numpy as np
    _HAS_CV2 = True
except ImportError:
    cv2 = None
    np = None
    _HAS_CV2 = False

try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

# ═══════════════════════════════════════════════════════════════════
#  CONFIGURACIÓN Y DEPENDENCIAS
# ═══════════════════════════════════════════════════════════════════
MAX_FILE_BYTES = 1000 * 1024 * 1024
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_ZIP_BYTES = 500 * 1024 * 1024
MAX_ZIP_UNCOMPRESSED_BYTES = 1500 * 1024 * 1024
MAX_ZIP_ENTRIES = 5000
MAX_ZIP_ENTRY_BYTES = 20 * 1024 * 1024
MAX_ROWS = 20_000
TRANSLATE_MAX_RETRIES = 2
XLSX_MAGIC = b"PK\x03\x04"
ALLOWED_EXTENSIONS = {".xlsx", ".xlsm"}
EXTENSIONES_IMAGEN_PERMITIDAS = frozenset({".jpg", ".jpeg", ".png", ".webp"})
_CARPETAS_RESERVADAS = frozenset({"_huerfanas", "firmas"})
_PREFIJOS_HUERFANA = ("HUERFANA_", "PDF_HUERFANA_PAG_")
CBM_MIN, CBM_MAX = 0.001, 300.0
_TESSERACT_WHITELIST = "-c tessedit_char_whitelist=0123456789No.N°º"
MODOS_ESCANEO_VALIDOS = frozenset({"color", "bw", "original"})
ESCANEO_MODO_DEFAULT = "color"
ESCANEO_INTENSIDAD_DEFAULT = 55

# DeepSeek API (traducción por lotes) y rutas locales
_PROCESADOR_DIR = os.path.dirname(os.path.abspath(__file__))
ENV_FILE_PATH = os.path.join(_PROCESADOR_DIR, ".env")
TRADUCCIONES_CACHE_PATH = os.path.join(_PROCESADOR_DIR, "traducciones_cache.json")
DEEPSEEK_API_KEY_ENV = "DEEPSEEK_API_KEY"
WMS_SERVER_URL_ENV = "WMS_SERVER_URL"
_DEEPSEEK_PLACEHOLDER = "sk-reemplazar-con-tu-api-key"


def _cargar_env_local(env_path: str = ENV_FILE_PATH) -> None:
    """Carga variables desde el archivo .env local sin sobrescribir el entorno actual."""
    if load_dotenv is not None:
        if os.path.isfile(env_path):
            load_dotenv(dotenv_path=env_path, override=False)
        load_dotenv(override=False)
        return
    if not os.path.isfile(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8") as f:
            for raw_linea in f:
                linea = raw_linea.strip()
                if not linea or linea.startswith("#"):
                    continue
                if linea.startswith("export "):
                    linea = linea[7:].strip()
                if "=" not in linea:
                    continue
                clave, valor = linea.split("=", 1)
                clave = clave.strip()
                valor = valor.strip()
                if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in ("'", '"'):
                    valor = valor[1:-1]
                if clave:
                    os.environ.setdefault(clave, valor)
    except OSError:
        pass


_cargar_env_local(ENV_FILE_PATH)


def _parse_int_env(nombre: str, default: int, minimo: int = 1) -> int:
    raw = (os.getenv(nombre) or "").strip()
    if not raw:
        return default
    try:
        val = int(raw)
        return val if val >= minimo else default
    except ValueError:
        return default


DEEPSEEK_API_URL = os.getenv("DEEPSEEK_API_URL", "https://api.deepseek.com/chat/completions")
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-flash")
DEEPSEEK_CONNECT_TIMEOUT = 20
DEEPSEEK_TIMEOUT = _parse_int_env("DEEPSEEK_TIMEOUT", 300, minimo=30)
DEEPSEEK_MAX_RETRIES = 3
DEEPSEEK_MAX_ITEMS = 50
DEEPSEEK_MAX_CHARS = 8_000

_HOST_SIN_ESQUEMA_RE = re.compile(
    r"^(?:localhost|\d{1,3}(?:\.\d{1,3}){3}|[a-z0-9-]+(?:\.[a-z0-9-]+)+)(?::\d{1,5})?(?:/\S*)?$",
    re.IGNORECASE,
)


def normalizar_server_url(server_url: str) -> Optional[str]:
    """Valida y normaliza una URL del backend (acepta dominios sin esquema y localhost)."""
    limpia = (server_url or "").strip().rstrip("/")
    if not limpia or any(ch.isspace() for ch in limpia):
        return None
    if "://" in limpia:
        if re.match(r"^https?://[^\s/]+", limpia, re.IGNORECASE):
            return limpia
        return None
    if _HOST_SIN_ESQUEMA_RE.match(limpia):
        low = limpia.lower()
        esquema = "http://" if (
            low == "localhost"
            or low.startswith(("localhost:", "localhost/", "127.", "0.0.0.0"))
        ) else "https://"
        return f"{esquema}{limpia}"
    return None


def guardar_variable_en_env(clave: str, valor: str, env_path: str = ENV_FILE_PATH) -> bool:
    """Guarda una variable KEY=VALUE en el archivo .env de forma atómica y actualiza os.environ."""
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", clave or ""):
        return False
    limpia = (valor or "").strip()
    if not limpia or "\n" in limpia or "\r" in limpia:
        return False

    lineas_nuevas: list[str] = []
    if os.path.isfile(env_path):
        with open(env_path, "r", encoding="utf-8") as f:
            lineas_orig = f.read().splitlines()
        reemplazada = False
        patron_clave = re.compile(rf"^\s*(?:export\s+)?{re.escape(clave)}\s*=")
        for linea in lineas_orig:
            if patron_clave.match(linea):
                if not reemplazada:
                    lineas_nuevas.append(f"{clave}={limpia}")
                    reemplazada = True
            else:
                lineas_nuevas.append(linea)
        if not reemplazada:
            lineas_nuevas.append(f"{clave}={limpia}")
    else:
        lineas_nuevas = [f"{clave}={limpia}"]
        if clave != DEEPSEEK_API_KEY_ENV:
            key_env = (os.getenv(DEEPSEEK_API_KEY_ENV) or "").strip()
            if (
                key_env
                and "\n" not in key_env
                and "\r" not in key_env
                and set(key_env) != {"*"}
                and key_env != _DEEPSEEK_PLACEHOLDER
            ):
                lineas_nuevas.append(f"{DEEPSEEK_API_KEY_ENV}={key_env}")
        if clave != "DEEPSEEK_MODEL":
            lineas_nuevas.append(f"DEEPSEEK_MODEL={os.getenv('DEEPSEEK_MODEL', DEEPSEEK_MODEL)}")
        if clave != "DEEPSEEK_API_URL":
            lineas_nuevas.append(f"DEEPSEEK_API_URL={os.getenv('DEEPSEEK_API_URL', DEEPSEEK_API_URL)}")
        if clave != WMS_SERVER_URL_ENV:
            url_env = normalizar_server_url(os.getenv(WMS_SERVER_URL_ENV) or "") or ""
            lineas_nuevas.append(f"{WMS_SERVER_URL_ENV}={url_env}")

    dir_destino = os.path.dirname(os.path.abspath(env_path))
    if dir_destino:
        os.makedirs(dir_destino, exist_ok=True)

    tmp_path = f"{env_path}.tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lineas_nuevas) + "\n")
        os.replace(tmp_path, env_path)
        if os.name == "posix":
            os.chmod(env_path, 0o600)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise

    os.environ[clave] = limpia
    return True


def guardar_deepseek_api_key_en_env(api_key: str, env_path: str = ENV_FILE_PATH) -> bool:
    """Valida y guarda DEEPSEEK_API_KEY en el .env local."""
    limpia = (api_key or "").strip()
    if not limpia or set(limpia) == {"*"} or limpia == _DEEPSEEK_PLACEHOLDER:
        return False
    return guardar_variable_en_env(DEEPSEEK_API_KEY_ENV, limpia, env_path)


def guardar_server_url_en_env(server_url: str, env_path: str = ENV_FILE_PATH) -> bool:
    """Valida, normaliza y guarda WMS_SERVER_URL en el .env local sin barra final."""
    normalizada = normalizar_server_url(server_url)
    if normalizada is None:
        return False
    return guardar_variable_en_env(WMS_SERVER_URL_ENV, normalizada, env_path)

try:
    from deep_translator import MyMemoryTranslator
    _MYMEMORY_AVAILABLE = True
except ImportError:
    _MYMEMORY_AVAILABLE = False

try:
    from PIL import Image, ImageChops, ImageEnhance, ImageFilter, ImageOps
    _HAS_PIL = True
    _HAS_IMAGEFILTER = True
except ImportError:
    Image = ImageChops = ImageEnhance = ImageFilter = ImageOps = None
    _HAS_PIL = False
    _HAS_IMAGEFILTER = False

try:
    import pytesseract
    _HAS_PYTESSERACT = True
except ImportError:
    pytesseract = None
    _HAS_PYTESSERACT = False

_TESSERACT_BIN = shutil.which("tesseract")
_OCR_AVAILABLE = bool(_TESSERACT_BIN and _HAS_PYTESSERACT and _HAS_PIL)


class ProcesoCanceladoError(Exception):
    """Se lanza cuando el usuario cancela el procesamiento."""


def _check_cancel(cancel_event: Optional[threading.Event]) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise ProcesoCanceladoError("Procesamiento cancelado por el usuario.")


# ═══════════════════════════════════════════════════════════════════
#  UTILIDADES PURAS Y DETECTORES ESTRUCTURALES
# ═══════════════════════════════════════════════════════════════════
def parse_float(value: Any) -> float:
    if value is None or isinstance(value, bool):
        return 0.0
    if isinstance(value, (int, float)):
        n = float(value)
        return n if math.isfinite(n) else 0.0
    if isinstance(value, str):
        try:
            n = float(value.strip().replace(",", "."))
            return n if math.isfinite(n) else 0.0
        except (ValueError, AttributeError):
            return 0.0
    try:
        n = float(value)
        return n if math.isfinite(n) else 0.0
    except (TypeError, ValueError):
        return 0.0


_QTY_RE = re.compile(
    r"^\s*(\d{1,9}(?:[.,]\d+)?)\s*"
    r"(?:件|箱|托|托盘|木架|木箱|卷|桶|包|套|个|pcs|ctns?|cartons?)?\s*$",
    re.IGNORECASE,
)
_QTY_PAREN_RE = re.compile(r"^\s*(\d{1,9})\s*[\(（][^\)）]*[\)）]\s*$")
_DATE_RE = re.compile(r"^\s*\d{2,4}[./-]\d{1,2}[./-]\d{1,2}\s*日?\s*$")
_PREFIJO_FACTURA_RE = re.compile(r"^(单号|票号|NO|N[°º])[\.\:\s：．\-]*", re.IGNORECASE)
_FACTURA_CEROS_RE = re.compile(r"^0{2,}\d{3,10}$")


def parse_int_qty(value: Any) -> Optional[int]:
    """Acepta 5, '5', '5.0', '1托', '1托盘', '2托', '1(托)', '1(木架)', '3件'."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        f = float(value)
        return int(f) if math.isfinite(f) and f > 0 else None
    s = str(value).strip().replace("（", "(").replace("）", ")")
    if not s:
        return None
    m = _QTY_RE.match(s) or _QTY_PAREN_RE.match(s)
    if not m:
        return None
    try:
        f = float(m.group(1).replace(",", "."))
        if not math.isfinite(f):
            return None
        v = int(f)
    except (TypeError, ValueError, OverflowError):
        return None
    return v if v > 0 else None


def _es_cbm(v: Any, permitir_entero: bool = False) -> Optional[float]:
    if v is None or isinstance(v, bool):
        return None
    try:
        n = float(str(v).strip().replace(",", "."))
    except (ValueError, TypeError):
        return None
    if math.isfinite(n) and 0.0001 <= n <= CBM_MAX:
        if permitir_entero or n != int(n):
            return round(n, 4)
    return None


def detectar_cbm(row: tuple, col_cbm_dinamica: Optional[int] = None) -> float:
    if col_cbm_dinamica is not None and 0 <= col_cbm_dinamica < len(row):
        exacto = _es_cbm(row[col_cbm_dinamica], permitir_entero=True)
        if exacto is not None:
            if col_cbm_dinamica + 1 < len(row):
                cobrado = _es_cbm(row[col_cbm_dinamica + 1], permitir_entero=True)
                # Solo aceptar el "cobrado" si es comparable; evita 0,0596 -> 0,596.
                if cobrado is not None and 0.5 <= cobrado / exacto <= 2.0:
                    return round(cobrado, 4)
            return round(exacto, 4)

    # Fallback: recorrer TODAS las columnas, no solo las últimas 12.
    for c_idx in range(len(row) - 1, 0, -1):
        n1 = _es_cbm(row[c_idx], permitir_entero=True)
        n2 = _es_cbm(row[c_idx - 1], permitir_entero=True)
        if n1 is not None and n1 == n2:
            return round(n1, 4)
    for c_idx in range(len(row) - 1, -1, -1):
        n = _es_cbm(row[c_idx], permitir_entero=False)
        if n is not None:
            return round(n, 4)
    return 0.0


def detectar_medida_con_col(row: tuple, cols=None) -> tuple[Optional[str], Optional[int]]:
    if cols is None:
        cols = range(2, min(10, len(row)))
    for c_idx in cols:
        if c_idx < len(row) and row[c_idx] is not None:
            s = str(row[c_idx]).strip()
            if "\n" in s or any("\u4e00" <= ch <= "\u9fff" for ch in s):
                continue
            if re.search(r"^\d+(?:[.,]\d+)?\s*[\*×xX]\s*\d+(?:[.,]\d+)?\s*[\*×xX]\s*\d+(?:[.,]\d+)?$", s):
                return s, c_idx
    return None, None


def _es_peso_valido(v: Any) -> Optional[float]:
    if v is None:
        return None
    if isinstance(v, str):
        s = v.strip()
        if not s or "*" in s or "×" in s:
            return None
        # Solo rechazar fechas COMPLETAS (2025.11.10), no 14.2 / 20.5 / 100.5.
        if _DATE_RE.match(s):
            return None
    n = parse_float(v)
    if 0.001 <= n <= 500_000.0:
        return round(n, 2)
    return None


def detectar_pesos_item(
    row: tuple, qty: Optional[int], col_peso_u: Optional[int],
    col_peso_t: Optional[int], col_medida_idx: Optional[int], col_qty: int,
) -> tuple[float, float]:
    pu, pt = None, None
    c_u, c_t = col_peso_u, col_peso_t

    if c_u is None and c_t is None:
        if col_medida_idx is not None and col_medida_idx > col_qty:
            c_u, c_t = col_medida_idx + 1, col_medida_idx + 2
        else:
            c_u, c_t = col_qty + 3, col_qty + 4

    if c_u is not None and 0 <= c_u < len(row):
        pu = _es_peso_valido(row[c_u])
    if c_t is not None and 0 <= c_t < len(row):
        pt = _es_peso_valido(row[c_t])

    cant = qty if (qty and qty > 0) else 1
    if pu is not None and pt is None:
        pt = round(pu * cant, 2)
    elif pt is not None and pu is None:
        pu = round(pt / cant, 2)

    return (pu or 0.0), (pt or 0.0)


def limpiar_numero_factura(val: Any) -> Optional[str]:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, float):
        if not math.isfinite(val) or not val.is_integer():
            return None
        val_str = str(int(val))
    else:
        val_str = str(val).strip().upper()
    if not val_str:
        return None
    clean = re.sub(r"^(单号|票号|NO|N[°º])[\.\:\s：．\-]*", "", val_str).strip()
    if clean.endswith(".0"):
        clean = clean[:-2]
    if not clean or not clean.isdigit() or not (4 <= len(clean) <= 12):
        return None
    sin_ceros = clean.lstrip("0").strip()
    return sin_ceros if (sin_ceros and 3 <= len(sin_ceros) <= 12) else None


def _factura_creible(val: Any) -> Optional[str]:
    """Solo acepta facturas con prefijo o con ceros a la izquierda.

    Evita que 1440 (cantidad), 1702 (importe) o 1078 (precio) se confundan
    con números de factura cuando la celda real está vacía.
    """
    if val is None or isinstance(val, bool):
        return None
    s = str(val).strip()
    if not s:
        return None
    if _PREFIJO_FACTURA_RE.match(s) or _FACTURA_CEROS_RE.match(s):
        return limpiar_numero_factura(s)
    return None


def detectar_inv_no(
    row: tuple,
    col_inv_dinamica: Optional[int] = None,
    permitir_numerico_en_col_dinamica: bool = False,
) -> tuple[Optional[str], Optional[int]]:
    cols_a_revisar = []
    if col_inv_dinamica is not None:
        cols_a_revisar.append(col_inv_dinamica)
    for c in (18, 17, 16, 15, 14):
        if c not in cols_a_revisar:
            cols_a_revisar.append(c)

    for col_idx in cols_a_revisar:
        if col_idx < 10:
            continue
        if 0 <= col_idx < len(row) and row[col_idx] is not None:
            if col_idx == col_inv_dinamica and permitir_numerico_en_col_dinamica:
                clean = limpiar_numero_factura(row[col_idx])
            else:
                clean = _factura_creible(row[col_idx])
            if clean:
                return clean, col_idx
    return None, None


def elegir_col_inv(todas_filas) -> tuple[Optional[int], bool]:
    """Elige la columna de factura e indica si debe aceptar números puros (sin prefijo/ceros)."""
    score: dict[int, int] = {}
    score_prefijo_o_ceros: dict[int, int] = {}
    score_numerico: dict[int, int] = {}
    for row in todas_filas[:MAX_ROWS]:
        for c, val in enumerate(row):
            if c < 10 or val is None or isinstance(val, bool):
                continue
            if isinstance(val, float):
                if not math.isfinite(val) or not val.is_integer():
                    continue
                s = str(int(val))
            else:
                s = str(val).strip()
            if not s:
                continue
            if _PREFIJO_FACTURA_RE.match(s):
                score[c] = score.get(c, 0) + 5
                score_prefijo_o_ceros[c] = score_prefijo_o_ceros.get(c, 0) + 1
            elif _FACTURA_CEROS_RE.match(s):
                score[c] = score.get(c, 0) + 3
                score_prefijo_o_ceros[c] = score_prefijo_o_ceros.get(c, 0) + 1
            elif c >= 12 and re.fullmatch(r"\d{4,12}(?:\.0+)?", s):
                score[c] = score.get(c, 0) + 1
                score_numerico[c] = score_numerico.get(c, 0) + 1
    if not score:
        return None, False
    col_elegida = max(score, key=score.get)
    permitir_numerico_puro = (
        sum(score_prefijo_o_ceros.values()) == 0
        and score_numerico.get(col_elegida, 0) > 0
    )
    return col_elegida, permitir_numerico_puro


def elegir_col_cbm(todas_filas, col_inv: Optional[int]) -> Optional[int]:
    """Sin cabecera, infiere la columna de CBM aunque la hoja sea ancha."""
    if col_inv is None:
        return None
    cand = {}
    for row in todas_filas[:300]:
        for c, val in enumerate(row):
            if c == col_inv:
                continue
            if _es_cbm(val, permitir_entero=True) is not None:
                cand[c] = cand.get(c, 0) + 1
    for c in (col_inv - 4, col_inv - 5, col_inv - 3):
        if cand.get(c, 0) >= 3:
            return c
    return max(cand, key=cand.get) if cand else None


def detectar_serial_contenedor(row: tuple) -> Optional[str]:
    for cell in row:
        if cell is None:
            continue
        s = str(cell).strip()
        if not s:
            continue
        if "柜号" in s:
            m = re.search(r"柜号[\:\：\s]*([A-Za-z0-9]+)", s)
            if m:
                return m.group(1).upper()
        m_iso = re.search(r"\b([A-Z]{4})\s*(\d{6})\s*[\(\（]?(\d)[\)\）]?", s)
        if m_iso:
            return f"{m_iso.group(1)}{m_iso.group(2)}{m_iso.group(3)}"
    return None


def es_fila_resumen_contenedor(row: tuple) -> bool:
    if detectar_serial_contenedor(row):
        for cell in row:
            if cell is not None and re.search(r"^\d+\s*[件仵]$", str(cell).strip()):
                return True
    return False


def es_fila_cabecera_tabla(row: tuple) -> bool:
    row_strs = [str(c).upper().replace(" ", "") if c is not None else "" for c in row[:10]]
    hits = sum(1 for v in row_strs if any(kw in v for kw in ("产品", "品名", "客户编号", "件数", "尺寸", "数量", "CTNS")))
    return hits >= 2


def es_fila_trampa(desc: str) -> bool:
    if not desc:
        return False
    s = desc.strip()
    if re.match(r"^[0-9\-\s\+\(\)]{10,20}$", s):
        return True
    if s.startswith("共") and ("件" in s or "柜" in s or "卷" in s):
        return True
    if re.match(r"^\d+\s*[件仵卷]$", s):
        return True
    return False


def _parece_referencia(desc: str) -> bool:
    if not desc:
        return False
    s = desc.strip()
    if any("\u4e00" <= ch <= "\u9fff" for ch in s):
        return False
    if re.match(r"^[A-ZÁÉÍÓÚÑÜ ]+$", s) and len(s) >= 3:
        return True
    if re.match(r"^[A-Z0-9\-]{4,15}$", s):
        return True
    return False


KEYWORDS_NOTA_OPERATIVA = (
    "备注", "分开", "装柜", "柜装", "合共", "余货", "不要送", "先不要",
    "到货", "已开票", "票已开", "票包含", "票在", "上柜", "注意",
    "留意", "说明", "一起送", "装了", "包含", "另外", "请车", "送过去",
    "收到", "通知", "发往", "地址", "仓库", "自提", "自取", "代收",
    "转交", "勿送", "暂存", "等通知", "木架", "打木架", "易碎", "小心",
)

DESTINOS_VENEZUELA = {
    "SAN CRISTOBAL", "SAN CRISTÓBAL", "VALENCIA", "CARACAS", "MARACAIBO",
    "BARQUISIMETO", "MARACAY", "MATURIN", "MATURÍN", "PUERTO ORDAZ",
    "BARINAS", "MERIDA", "MÉRIDA", "CUMANA", "CUMANÁ", "LECHERIA",
    "CORO", "PUNTO FIJO", "ACARIGUA", "GUANARE", "TRUJILLO", "VALERA",
    "EL VIGIA", "CIUDAD BOLIVAR", "PUERTO LA CRUZ", "MARGARITA",
    "LA GUAIRA", "CHARALLAVE", "GUARENAS", "GUATIRE", "LOS TEQUES",
    "CAGUA", "TURMERO", "SAN FELIPE", "CARORA", "CABIMAS", "CIUDAD OJEDA",
}


def es_texto_nota_operativa(texto: str) -> bool:
    if not texto:
        return False
    s = texto.strip()
    s_upper = s.upper()
    if s_upper in DESTINOS_VENEZUELA or any(ciudad in s_upper for ciudad in DESTINOS_VENEZUELA):
        return True
    if any(kw in s for kw in KEYWORDS_NOTA_OPERATIVA):
        return True
    if re.search(r"\d+\s*柜", s) or re.search(r"\d+\s*[件卷桶箱]", s):
        return True
    return False


def sanitize_folder_name(
    raw: Any, fallback: str = "sin_nombre", *, bloquear_reservadas: bool = True,
) -> str:
    """Normaliza un segmento de carpeta con la misma regla que rutas_seguras.sanitizar_carpeta_ruta."""
    if raw is None:
        return fallback
    limpio = "".join(c for c in str(raw) if c.isalnum() or c in " -_").strip()
    limpio = limpio.strip(".")
    if not limpio:
        return fallback
    if bloquear_reservadas and limpio.casefold() in _CARPETAS_RESERVADAS:
        return fallback
    return limpio


def sanitize_prefix(prefijo: Any, fallback: str = "IMG") -> str:
    """Normaliza un prefijo de archivo compatible con rutas_seguras.sanitizar_prefijo_archivo."""
    texto = str(prefijo or "").strip().replace("\\", "_").replace("/", "_")
    limpio = "".join(c if (c.isalnum() or c in "-_") else "_" for c in texto).strip("._")
    return limpio or fallback


def _detectar_extension_real(data: bytes) -> Optional[str]:
    if not data:
        return None
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None


def _normalizar_bytes_imagen(
    data: bytes, ext_sugerida: str = "", rotar_angulo: int = 0,
) -> Optional[tuple[bytes, str]]:
    """Valida firma binaria y opcionalmente rota o convierte formatos legibles a PNG/JPG."""
    if not data:
        return None
    ang = rotar_angulo % 360
    ext_real = _detectar_extension_real(data)
    if ang == 0 and ext_real in EXTENSIONES_IMAGEN_PERMITIDAS:
        if len(data) > MAX_IMAGE_BYTES or len(data) > MAX_ZIP_ENTRY_BYTES:
            return None
        return data, ext_real

    if not _HAS_PIL:
        return None

    try:
        img = Image.open(io.BytesIO(data))
        img.load()
        img = ImageOps.exif_transpose(img)
        if ang != 0:
            img = img.rotate(ang, expand=True)

        tiene_alfa = img.mode in ("RGBA", "LA") or (
            img.mode == "P" and "transparency" in img.info
        )
        out = io.BytesIO()
        if tiene_alfa:
            img.convert("RGBA").save(out, format="PNG", optimize=True)
            ext_out = ".png"
        else:
            img.convert("RGB").save(out, format="JPEG", quality=85, optimize=True)
            ext_out = ".jpg"

        out_bytes = out.getvalue()
        if not out_bytes or len(out_bytes) > MAX_IMAGE_BYTES or len(out_bytes) > MAX_ZIP_ENTRY_BYTES:
            return None
        return out_bytes, ext_out
    except Exception:
        return None


# ═══════════════════════════════════════════════════════════════════
#  MEJORA DE FACTURAS ESTILO CAMSCANNER (REALCE MÁGICO / ENDEREZADO)
# ═══════════════════════════════════════════════════════════════════
def extraer_numero_parentesis(ruta_excel: str) -> str:
    """Extrae el número dentro de paréntesis chinos （） o estándar () del nombre del Excel."""
    nombre_base = os.path.splitext(os.path.basename(ruta_excel))[0]

    coincidencia = re.search(r"[（(]\s*(\d+)\s*[）)]", nombre_base)
    if coincidencia:
        return coincidencia.group(1)

    coincidencia_texto = re.search(r"[（(]\s*([^）)]+?)\s*[）)]", nombre_base)
    if coincidencia_texto:
        limpio = re.sub(r"[^\w\-]", "_", coincidencia_texto.group(1).strip())
        if limpio:
            return limpio

    return re.sub(r"[^\w\-]", "_", nombre_base).strip("_") or "guia"


def extraer_contenedor_parentesis(ruta_excel: str) -> Optional[str]:
    """Devuelve el número o código dentro de （...） o (...) si existe; None en caso contrario."""
    nombre_base = os.path.splitext(os.path.basename(ruta_excel))[0]
    coincidencia = re.search(r"[（(]\s*(\d+)\s*[）)]", nombre_base)
    if coincidencia:
        return coincidencia.group(1)
    coincidencia_texto = re.search(r"[（(]\s*([^）)]+?)\s*[）)]", nombre_base)
    if coincidencia_texto:
        limpio = re.sub(r"[^\w\-]", "_", coincidencia_texto.group(1).strip()).strip("_")
        if limpio:
            return limpio
    return None


def ordenar_puntos(pts):
    """Ordena 4 coordenadas en: arriba-izq, arriba-der, abajo-der, abajo-izq."""
    rect = np.zeros((4, 2), dtype="float32")
    s = pts.sum(axis=1)
    rect[0] = pts[np.argmin(s)]
    rect[2] = pts[np.argmax(s)]

    diff = np.diff(pts, axis=1)
    rect[1] = pts[np.argmin(diff)]
    rect[3] = pts[np.argmax(diff)]
    return rect


def angulos_interiores_validos(rect, min_deg: float = 70.0, max_deg: float = 110.0) -> bool:
    """Verifica que las 4 esquinas formen un cuadrilátero cercano a un rectángulo."""
    for i in range(4):
        p0 = rect[i]
        p1 = rect[(i + 1) % 4]
        p2 = rect[(i + 3) % 4]
        v1 = p1 - p0
        v2 = p2 - p0
        norma = float(np.linalg.norm(v1) * np.linalg.norm(v2))
        if norma < 1e-5:
            return False
        cos_ang = np.clip(float(np.dot(v1, v2)) / norma, -1.0, 1.0)
        ang = float(np.degrees(np.arccos(cos_ang)))
        if not (min_deg <= ang <= max_deg):
            return False
    return True


def intentar_recorte_hoja_externa(imagen):
    """Recorta perspectiva solo si existe un fondo oscuro real alrededor del papel."""
    if not _HAS_CV2 or imagen is None or imagen.shape[0] < 100 or imagen.shape[1] < 100:
        return imagen
    h, w = imagen.shape[:2]
    area_total = float(h * w)
    lab = cv2.cvtColor(imagen, cv2.COLOR_BGR2LAB)
    L = lab[:, :, 0]

    margen_y = max(4, int(h * 0.03))
    margen_x = max(4, int(w * 0.03))
    borde_pixeles = np.concatenate(
        [
            L[:margen_y, :].ravel(),
            L[-margen_y:, :].ravel(),
            L[:, :margen_x].ravel(),
            L[:, -margen_x:].ravel(),
        ]
    )
    centro_pixeles = L[
        int(h * 0.25) : int(h * 0.75), int(w * 0.25) : int(w * 0.75)
    ].ravel()

    brillo_borde = float(np.percentile(borde_pixeles, 35))
    brillo_centro = float(np.median(centro_pixeles))

    if (brillo_centro - brillo_borde) < 35.0:
        return imagen

    umbral = int(np.clip((brillo_borde + brillo_centro) * 0.48, 60, 200))
    _, mascara = cv2.threshold(L, umbral, 255, cv2.THRESH_BINARY)

    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (15, 15))
    mascara = cv2.morphologyEx(mascara, cv2.MORPH_CLOSE, kernel)
    mascara = cv2.morphologyEx(mascara, cv2.MORPH_OPEN, kernel)

    contornos, _ = cv2.findContours(mascara, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contornos:
        return imagen

    mayor = max(contornos, key=cv2.contourArea)
    hull = cv2.convexHull(mayor)
    area = cv2.contourArea(hull)

    if not (0.45 * area_total <= area <= 0.93 * area_total):
        return imagen

    perimetro = cv2.arcLength(hull, True)
    aprox = cv2.approxPolyDP(hull, 0.025 * perimetro, True)
    if len(aprox) != 4:
        return imagen

    rect = ordenar_puntos(aprox.reshape(4, 2))
    if not angulos_interiores_validos(rect):
        return imagen

    centro = rect.mean(axis=0)
    rect = centro + (rect - centro) * 1.012
    rect[:, 0] = np.clip(rect[:, 0], 0, w - 1)
    rect[:, 1] = np.clip(rect[:, 1], 0, h - 1)

    (tl, tr, br, bl) = rect
    max_ancho = max(int(np.linalg.norm(br - bl)), int(np.linalg.norm(tr - tl)))
    max_alto = max(int(np.linalg.norm(tr - br)), int(np.linalg.norm(tl - bl)))

    if max_ancho < 100 or max_alto < 100:
        return imagen

    destino = np.array(
        [
            [0, 0],
            [max_ancho - 1, 0],
            [max_ancho - 1, max_alto - 1],
            [0, max_alto - 1],
        ],
        dtype="float32",
    )
    matriz = cv2.getPerspectiveTransform(rect, destino)
    return cv2.warpPerspective(
        imagen,
        matriz,
        (max_ancho, max_alto),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(255, 255, 255),
    )


def enderezar_por_lineas(imagen):
    """Detecta inclinación de líneas horizontales de la guía y nivela sin recortar bordes."""
    if not _HAS_CV2 or imagen is None or imagen.shape[0] < 100 or imagen.shape[1] < 100:
        return imagen
    h, w = imagen.shape[:2]
    gris = cv2.cvtColor(imagen, cv2.COLOR_BGR2GRAY)

    inv = cv2.adaptiveThreshold(
        gris, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 25, 15
    )

    ancho_kernel = max(40, w // 12)
    kernel_horiz = cv2.getStructuringElement(cv2.MORPH_RECT, (ancho_kernel, 1))
    lineas_h = cv2.morphologyEx(inv, cv2.MORPH_OPEN, kernel_horiz)

    segmentos = cv2.HoughLinesP(
        lineas_h,
        rho=1,
        theta=np.pi / 720,
        threshold=max(60, w // 10),
        minLineLength=max(80, w // 6),
        maxLineGap=15,
    )

    if segmentos is None:
        return imagen

    angulos = []
    for seg in segmentos:
        coords = np.asarray(seg).reshape(-1)
        if coords.size < 4:
            continue
        x1, y1, x2, y2 = int(coords[0]), int(coords[1]), int(coords[2]), int(coords[3])
        dx = x2 - x1
        dy = y2 - y1
        if abs(dx) < 40:
            continue
        ang = float(np.degrees(np.arctan2(dy, dx)))
        if ang > 45:
            ang -= 90
        elif ang < -45:
            ang += 90
        if abs(ang) <= 10.0:
            angulos.append(ang)

    if not angulos:
        return imagen

    angulo_mediana = float(np.median(angulos))
    if abs(angulo_mediana) < 0.15:
        return imagen

    matriz_rot = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angulo_mediana, 1.0)
    return cv2.warpAffine(
        imagen,
        matriz_rot,
        (w, h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(255, 255, 255),
    )


def _decodificar_bgr_con_rotacion(raw_bytes: bytes, rotar_angulo: int = 0):
    """Decodifica imagen aplicando EXIF y rotación CCW gruesa (0/90/180/270)."""
    if not _HAS_CV2 or not raw_bytes:
        return None
    arr = np.frombuffer(raw_bytes, np.uint8)
    imagen = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if imagen is None and _HAS_PIL:
        try:
            pil_im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw_bytes))).convert("RGB")
            imagen = cv2.cvtColor(np.asarray(pil_im), cv2.COLOR_RGB2BGR)
        except Exception:
            return None
    if imagen is None:
        return None
    ang = rotar_angulo % 360
    if ang == 90:
        imagen = cv2.rotate(imagen, cv2.ROTATE_90_COUNTERCLOCKWISE)
    elif ang == 180:
        imagen = cv2.rotate(imagen, cv2.ROTATE_180)
    elif ang == 270:
        imagen = cv2.rotate(imagen, cv2.ROTATE_90_CLOCKWISE)
    return imagen


def _codificar_imagen_camscanner(
    img_np, formato_salida: str = ".jpg", calidad_jpg: int = 88,
) -> Optional[bytes]:
    """Codifica imagen procesada garantizando tamaño <= MAX_IMAGE_BYTES."""
    if not _HAS_CV2 or img_np is None:
        return None
    fmt = (formato_salida or ".jpg").lower()
    if fmt == ".png":
        ok, buf = cv2.imencode(".png", img_np)
        if ok:
            raw = buf.tobytes()
            if len(raw) <= MAX_IMAGE_BYTES and len(raw) <= MAX_ZIP_ENTRY_BYTES:
                return raw

    opt_flags = [cv2.IMWRITE_JPEG_OPTIMIZE, 1] if hasattr(cv2, "IMWRITE_JPEG_OPTIMIZE") else []
    for cal in (int(calidad_jpg), 80, 72):
        ok, buf = cv2.imencode(
            ".jpg", img_np, [cv2.IMWRITE_JPEG_QUALITY, max(50, min(95, cal)), *opt_flags]
        )
        if ok:
            raw = buf.tobytes()
            if len(raw) <= MAX_IMAGE_BYTES and len(raw) <= MAX_ZIP_ENTRY_BYTES:
                return raw

    h, w = img_np.shape[:2]
    mayor = max(h, w)
    if mayor > 2400:
        esc = 2400.0 / mayor
        redim = cv2.resize(
            img_np, (max(1, int(w * esc)), max(1, int(h * esc))), interpolation=cv2.INTER_AREA
        )
        ok, buf = cv2.imencode(".jpg", redim, [cv2.IMWRITE_JPEG_QUALITY, 82, *opt_flags])
        if ok:
            raw = buf.tobytes()
            if len(raw) <= MAX_IMAGE_BYTES and len(raw) <= MAX_ZIP_ENTRY_BYTES:
                return raw
    return None


def procesar_camscanner(
    raw_bytes: bytes,
    modo: str = ESCANEO_MODO_DEFAULT,
    enderezar: bool = True,
    intensidad: int = ESCANEO_INTENSIDAD_DEFAULT,
    *,
    rotar_angulo: int = 0,
    formato_salida: str = ".jpg",
    calidad_jpg: int = 88,
):
    """
    Replica el acabado 'Realce Mágico' de CamScanner para fotos de facturas del Excel:
    - Fondo blanco uniforme (#FFFFFF) mediante división de iluminación en LAB
    - Texto y tinta negro intenso y nítido
    - Conservación y realce de colores (números de guía rojos, sellos, bolígrafo)
    """
    if not _HAS_CV2 or not raw_bytes:
        return None, None

    modo_norm = modo if modo in MODOS_ESCANEO_VALIDOS else ESCANEO_MODO_DEFAULT
    intensidad_norm = max(15, min(90, int(intensidad)))

    imagen = _decodificar_bgr_con_rotacion(raw_bytes, rotar_angulo=rotar_angulo)
    if imagen is None:
        return None, None

    if modo_norm == "original":
        if enderezar:
            imagen = intentar_recorte_hoja_externa(imagen)
            imagen = enderezar_por_lineas(imagen)
            encoded = _codificar_imagen_camscanner(
                imagen, formato_salida=formato_salida, calidad_jpg=calidad_jpg
            )
            return (encoded or raw_bytes), imagen
        if (rotar_angulo % 360) != 0:
            encoded = _codificar_imagen_camscanner(
                imagen, formato_salida=formato_salida, calidad_jpg=calidad_jpg
            )
            return (encoded or raw_bytes), imagen
        return raw_bytes, imagen

    if enderezar:
        imagen = intentar_recorte_hoja_externa(imagen)
        imagen = enderezar_por_lineas(imagen)

    h, w = imagen.shape[:2]
    lab = cv2.cvtColor(imagen, cv2.COLOR_BGR2LAB)
    L, a, b = cv2.split(lab)

    escala = min(1.0, 520.0 / max(1, h, w))
    if escala < 1.0:
        L_peq = cv2.resize(
            L, (max(1, int(w * escala)), max(1, int(h * escala))), interpolation=cv2.INTER_AREA
        )
    else:
        L_peq = L.copy()

    k_morph = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17))
    fondo_peq = cv2.morphologyEx(L_peq, cv2.MORPH_CLOSE, k_morph)
    fondo_peq = cv2.GaussianBlur(fondo_peq, (0, 0), sigmaX=21, sigmaY=21)
    fondo = cv2.resize(fondo_peq, (w, h), interpolation=cv2.INTER_LINEAR)

    L_float = L.astype(np.float32)
    fondo_float = np.maximum(fondo.astype(np.float32), 1.0)
    L_norm = np.clip((L_float / fondo_float) * 246.0, 0, 255)

    factor = intensidad_norm / 100.0
    punto_negro = 35.0 + factor * 40.0
    punto_blanco = 242.0 - factor * 24.0

    L_niveles = (L_norm - punto_negro) * (255.0 / max(punto_blanco - punto_negro, 10.0))
    L_niveles = np.clip(L_niveles, 0, 255)

    gamma = 1.15 + factor * 0.20
    L_final = np.power(L_niveles / 255.0, gamma) * 255.0
    L_u8 = np.clip(L_final, 0, 255).astype(np.uint8)

    if modo_norm == "bw":
        desenfoque = cv2.GaussianBlur(L_u8, (0, 0), sigmaX=1.2)
        nitida = cv2.addWeighted(L_u8, 1.5, desenfoque, -0.5, 0)
        return _codificar_imagen_camscanner(
            nitida, formato_salida=formato_salida, calidad_jpg=calidad_jpg
        ), nitida

    a_float = a.astype(np.float32) - 128.0
    b_float = b.astype(np.float32) - 128.0

    peso_papel = np.clip((255.0 - L_niveles) / 22.0, 0.0, 1.0)
    boost_color = 1.35
    a_nuevo = np.clip(128.0 + a_float * boost_color * peso_papel, 0, 255).astype(np.uint8)
    b_nuevo = np.clip(128.0 + b_float * boost_color * peso_papel, 0, 255).astype(np.uint8)

    lab_resultado = cv2.merge([L_u8, a_nuevo, b_nuevo])
    bgr_resultado = cv2.cvtColor(lab_resultado, cv2.COLOR_LAB2BGR)

    suave = cv2.GaussianBlur(bgr_resultado, (0, 0), sigmaX=1.1)
    bgr_nitido = cv2.addWeighted(bgr_resultado, 1.45, suave, -0.45, 0)

    return _codificar_imagen_camscanner(
        bgr_nitido, formato_salida=formato_salida, calidad_jpg=calidad_jpg
    ), bgr_nitido


def numpy_a_qpixmap(img_np, max_w: int = 380, max_h: int = 320):
    """Convierte una imagen OpenCV (BGR o escala de grises) a QPixmap escalado de forma segura."""
    if not (_HAS_PYSIDE6 and _HAS_CV2) or img_np is None:
        return None
    if len(img_np.shape) == 2:
        h, w = img_np.shape
        raw = np.ascontiguousarray(img_np).tobytes()
        qimg = QImage(raw, w, h, w, QImage.Format_Grayscale8).copy()
    else:
        rgb = np.ascontiguousarray(cv2.cvtColor(img_np, cv2.COLOR_BGR2RGB))
        h, w, ch = rgb.shape
        qimg = QImage(rgb.tobytes(), w, h, ch * w, QImage.Format_RGB888).copy()

    return QPixmap.fromImage(qimg).scaled(
        max_w, max_h, Qt.KeepAspectRatio, Qt.SmoothTransformation
    )


def obtener_fotos_factura_preview_excel(excel_path: str) -> tuple[bytes, list[tuple[int, str]]]:
    """Lee un Excel y retorna (file_content, [(row_idx, media_name), ...]) de comprobantes."""
    with open(excel_path, "rb") as f:
        file_content = f.read()
    validate_file(file_content, excel_path)
    img_packer = LocalImagePacker(file_content)
    if img_packer.by_dispimg_id:
        wb_formulas = None
        try:
            wb_formulas = openpyxl.load_workbook(
                io.BytesIO(file_content), read_only=True, data_only=False
            )
            ws_formulas = wb_formulas.worksheets[0]
            img_packer.indexar_dispimg(list(ws_formulas.iter_rows(values_only=True)))
        except Exception:
            pass
        finally:
            if wb_formulas is not None:
                try:
                    wb_formulas.close()
                except Exception:
                    pass

    fotos = img_packer.fotos_comprobante(min_col=10)
    if not fotos and img_packer.by_cell:
        max_col = max((c for cols in img_packer.by_cell.values() for c in cols), default=0)
        fotos = img_packer.fotos_comprobante(min_col=max(0, max_col - 2))
    return file_content, fotos


_NOTA_DESC_RE = re.compile(
    r"(^备注\s*[:：]|^余货|余货(?:在)?\s*\d+\s*柜|^\d+\s*件\s*\d*\s*柜|"
    r"号装|已一起开票|已开票|票在|票已|票最后|下柜|上柜|分开装|装柜|"
    r"合共|装了|件在|柜装|一起送|勿送|未开票|到货|送货|请车|自提|暂存)",
    re.IGNORECASE,
)


def es_descripcion_no_item(desc: Optional[str], row: tuple = ()) -> bool:
    """True si la celda NO es una descripción de producto.

    Cubre notas de cierre, códigos de cliente, teléfonos, fechas, seriales,
    valores numéricos (CBM/importe) y el nombre/código del cliente de la fila.
    """
    if not desc:
        return True
    s = " ".join(str(desc).replace("\n", " ").split()).strip()
    if not s:
        return True
    if re.fullmatch(r"[\d.,\s%+\-/*×xX()（）]+", s):
        return True
    if _PREFIJO_FACTURA_RE.match(s):
        return True
    if re.search(r"0\d{3}[-\s]?\d{7,8}", s):
        return True
    if _DATE_RE.match(s):
        return True
    if detectar_serial_contenedor((s,)):
        return True
    if _NOTA_DESC_RE.search(s):
        return True
    if row:
        for c in (0, 1):
            if c < len(row) and row[c] is not None:
                if s.upper() == str(row[c]).strip().upper():
                    return True
    return False


def validate_file(file_content: bytes, filename: str) -> None:
    if not file_content:
        raise ValueError("El archivo está vacío.")
    if len(file_content) > MAX_FILE_BYTES:
        raise ValueError("Archivo demasiado grande.")
    ext = os.path.splitext(filename or "")[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError("Solo .xlsx / .xlsm permitidos.")
    if not file_content.startswith(XLSX_MAGIC):
        raise ValueError("No es un XLSX válido.")


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ═══════════════════════════════════════════════════════════════════
#  TRADUCCIÓN (Diccionario Local → Caché → DeepSeek API → MyMemory)
# ═══════════════════════════════════════════════════════════════════
DICCIONARIO_CHINO_ES = {
    "锂电池": "Batería de litio", "电池": "Batería", "充电器": "Cargador", "移动电源": "Batería portátil / Power bank",
    "充电宝": "Batería portátil / Power bank", "不间断电源": "UPS / Fuente de poder ininterrumpida",
    "应急电源": "Fuente de alimentación de emergencia", "电梯应急电源": "Fuente de energía de emergencia para ascensor",
    "电磁灶": "Cocina de inducción", "电磁炉": "Cocina de inducción", "声卡器": "Tarjeta de sonido", "声卡": "Tarjeta de sonido",
    "调音台": "Consola mezcladora de audio", "音响": "Equipo de sonido / Altavoz", "蓝牙音响": "Altavoz / Equipo de sonido Bluetooth",
    "蓝牙音箱": "Altavoz Bluetooth", "小喇叭": "Altavoz pequeño / Bocina", "无线麦克风": "Micrófono inalámbrico",
    "K歌麦克风": "Micrófono de karaoke", "收音机": "Radio", "逆变器": "Inversor de corriente", "变压器": "Transformador",
    "稳压器": "Estabilizador de voltaje", "转换器": "Convertidor", "电视转换器": "Convertidor de TV",
    "电源适配器": "Adaptador de corriente", "蓝牙适配器": "Adaptador Bluetooth", "蓝牙耳机": "Auriculares Bluetooth",
    "电线": "Cable eléctrico", "电缆": "Cable", "护套线": "Cable con funda protectora", "充电线": "Cable de carga",
    "苹果充电线": "Cable de carga Apple", "无线充电器": "Cargador inalámbrico", "苹果充电头": "Cabezal de carga Apple",
    "数据线": "Cable de datos", "电源线": "Cable de alimentación", "音频线": "Cable de audio",
    "三星充电头": "Cabezal de carga Samsung", "汽车充电器": "Cargador de coche", "电脑检测插头": "Conector de diagnóstico para PC",
    "插座": "Enchufe / Tomacorriente", "六位美式插座": "Regleta de enchufe americano de 6 tomas",
    "三孔保护器": "Protector de voltaje de 3 tomas", "九孔保护器": "Protector de voltaje de 9 tomas",
    "插头": "Enchufe (macho)", "开关": "Interruptor", "灯泡": "Bombilla", "灯": "Lámpara", "LED灯": "Lámpara LED",
    "LED头灯": "Linterna frontal LED", "头灯": "Linterna frontal", "口袋灯": "Luz de bolsillo", "夹子灯": "Lámpara de clip",
    "灯带": "Cinta / Tira de luces LED", "5050灯带": "Tira LED 5050", "2835灯带": "Tira LED 2835",
    "LED车灯": "Faro LED para vehículo", "户外灯": "Lámpara de exterior", "补光灯": "Luz de relleno LED",
    "太阳能灯": "Lámpara solar", "投影灯": "Lámpara de proyección", "投影仪": "Proyector", "太阳能板": "Panel solar",
    "光伏配件": "Accesorios fotovoltaicos", "太阳能发电机（木箱）": "Generador solar (caja de madera)",
    "发电机": "Generador eléctrico", "手电筒": "Linterna", "遥控器": "Control remoto", "耳机": "Auriculares",
    "耳机包装盒": "Caja de embalaje para auriculares", "音箱": "Altavoz", "麦克风": "Micrófono", "话筒": "Micrófono",
    "相机": "Cámara", "运动相机": "Cámara deportiva", "监控套装": "Kit de cámaras de seguridad",
    "智能手表": "Reloj inteligente (Smartwatch)", "手表": "Reloj", "电子钟": "Reloj electrónico", "计时器": "Temporizador",
    "手机壳": "Funda para teléfono", "苹果手机壳": "Funda para iPhone", "手机套": "Funda para teléfono",
    "手机膜": "Protector de pantalla (Mica) para teléfono", "钢化膜": "Vidrio templado protector",
    "真空贴膜机": "Máquina laminadora al vacío para micas", "贴膜机": "Máquina laminadora de micas",
    "苹果触控笔": "Lápiz táctil (Stylus) Apple", "手机支架": "Soporte para teléfono", "磁吸配件": "Accesorios magnéticos",
    "键盘+鼠标": "Teclado + Ratón", "键盘": "Teclado", "电脑": "Computadora", "游戏机+手柄": "Consola de videojuegos + Mando",
    "游戏机套装": "Kit de consola de videojuegos", "路由器": "Router", "随身WIFI": "WiFi portátil", "内存卡": "Tarjeta de memoria",
    "扫码仪": "Escáner de código de barras", "验钞机": "Detector / Contadora de billetes", "万能表": "Multímetro / Tester",
    "检测仪": "Equipo detector / probador", "探测器": "Detector", "手机信号放大器": "Amplificador de señal móvil",
    "电视机": "Televisor", "打印机": "Impresora", "烫画机": "Máquina estampadora térmica", "烫印机": "Máquina estampadora",
    "抖粉机": "Máquina sacudidora de polvo DTF", "冰箱风机": "Ventilador de frigorífico", "冰箱": "Frigorífico",
    "风机": "Ventilador (motor)", "风扇": "Ventilador", "小风扇": "Mini ventilador", "风叶": "Aspas de ventilador",
    "风轮": "Turbina / Rueda de ventilador", "除霜控制器": "Controlador de descongelación", "冷水塔": "Torre de enfriamiento de agua",
    "净水器": "Purificador de agua", "搅肉机": "Moledora / Picadora de carne", "制冰机": "Máquina fabricadora de hielo",
    "饮料封口机": "Máquina selladora de vasos", "颗粒机": "Máquina granuladora", "保压机": "Máquina de presurización",
    "粉碎机": "Máquina trituradora / molino", "玉米碎粒机": "Trituradora de maíz", "粉碎机配件": "Repuestos para trituradora",
    "漏斗配件": "Accesorios de tolva / embudo", "不锈钢漏斗配件": "Accesorios de tolva de acero inoxidable",
    "缝纫机": "Máquina de coser", "理发器": "Máquina cortapelos", "按摩器": "Masajeador", "吹风机": "Secador de cabello",
    "空调": "Aire acondicionado", "空调遮挡套": "Cubierta para aire acondicionado", "洗衣机": "Lavadora",
    "微波炉": "Microondas", "烤箱": "Horno", "烤炉": "Horno / Parrilla", "电饭煲": "Olla arrocera eléctrica",
    "热水器": "Calentador de agua", "吸尘器": "Aspiradora", "电风扇": "Ventilador eléctrico", "支架": "Soporte",
    "固定支架": "Soporte de fijación", "塑料水桶支架": "Soporte plástico para botellón de agua", "工具": "Herramienta",
    "扳手": "Llave (herramienta)", "棘轮扳手": "Llave de trinquete / rache", "多功能套筒": "Llave de vaso multifunción",
    "套筒": "Juego de llaves de vaso / dados", "53pc套筒": "Juego de llaves de vaso (53 pzs)",
    "46pc套筒": "Juego de llaves de vaso (46 pzs)", "螺丝刀": "Destornillador", "螺丝": "Tornillo", "螺母": "Tuerca",
    "螺纹牙套": "Inserto roscado", "一体钢钉": "Clavos de acero integrados", "U型钉": "Grapas / Clavos en U",
    "射钉枪": "Pistola fijadora de clavos", "迷你射钉枪": "Mini pistola de clavos", "锤子": "Martillo", "钳子": "Alicates",
    "钳": "Alicates / Pinza", "拆链器": "Cortacadenas", "钻头": "Brocas / Mechas para taladro", "砂纸": "Papel de lija",
    "抛光机": "Máquina pulidora", "钢丝刷": "Cepillo de alambre de acero", "电钻": "Taladro eléctrico",
    "电钻套装": "Kit de taladro eléctrico", "钻机套装": "Kit de perforadora / taladro", "单机钻机": "Taladro individual",
    "电动工具": "Herramienta eléctrica", "焊机": "Máquina de soldar", "电焊机": "Máquina de soldar",
    "恒温电焊机": "Estación de soldadura termostática / Cautín", "小型电焊机": "Máquina de soldar compacta",
    "恒温": "Termostático", "焊枪": "Pistola de soldar", "电烙": "Cautín / Soldador eléctrico", "焊锡丝": "Estaño para soldar",
    "热熔枪": "Pistola de silicona caliente", "热熔胶": "Barras de silicona termofusible", "绕线器": "Bobinadora de cable",
    "货架": "Estantería", "置物架": "Estante organizador", "鞋架": "Zapatera / Estante para zapatos",
    "浴室架": "Estante de baño", "挂钩": "Ganchos colgadores", "槽板挂勾": "Ganchos para panel ranurado",
    "槽扳挂勾": "Ganchos para panel ranurado", "电柜箱": "Gabinete eléctrico", "铁柜（配件）": "Gabinete de hierro (accesorios)",
    "高压气管": "Tubería de aire alta presión", "气管": "Tubería de aire", "水管": "Tubería de agua", "PE水管": "Tubería de agua PE",
    "波纹管": "Tubo corrugado", "水泵": "Bomba de agua", "充气泵": "Bomba infladora", "无线充气泵": "Bomba infladora inalámbrica",
    "打气筒": "Bomba manual de aire", "阀门": "Válvula", "轴承": "Rodamiento", "皮带": "Correa", "链条": "Cadena",
    "齿轮": "Engranaje", "钢卷": "Bobina de acero", "木枋": "Listones de madera", "木板": "Tableros de madera",
    "卡铁": "Abrazadera de hierro", "铁方块": "Bloques cuadrados de hierro", "沙网": "Malla para arena", "鸡网": "Malla gallinero",
    "双孔锁": "Cerradura de doble orificio", "儿童安全锁": "Cerradura de seguridad para niños",
    "门底密封条": "Burlete / Sello inferior para puerta", "电子秤": "Balanza electrónica", "西瓜秤": "Balanza comercial",
    "秤": "Balanza / Peso", "塑料袋": "Bolsas de plástico", "塑料": "Plástico", "塑料盒": "Caja plástica",
    "塑料条板": "Listones plásticos", "塑料板样品": "Muestra de placa plástica", "PVC板": "Placa de PVC", "亚克力": "Acrílico",
    "注塑机": "Máquina de inyección de plástico", "注塑机排水分流器": "Distribuidor de drenaje para máquina de inyección",
    "模具": "Molde", "冰模具": "Molde para hielo", "螺杆配件（木箱）": "Repuestos de husillo/tornillo (caja de madera)",
    "螺杆头": "Cabezal de husillo", "牛仔裤": "Pantalón vaquero", "衣服": "Ropa", "服装": "Ropa / Prendas de vestir",
    "宠物衣服": "Ropa para mascotas", "L码衣服": "Ropa talla L", "小码衣服": "Ropa talla S",
    "套装雨衣": "Conjunto impermeable de lluvia", "牛津网雨衣": "Impermeable de tela Oxford", "裤子": "Pantalón",
    "T恤": "Camiseta", "衬衫": "Camisa", "外套": "Chaqueta", "网衣": "Ropa de malla", "鞋": "Zapatos", "鞋子": "Zapatos",
    "运动鞋": "Zapatillas deportivas", "袜子": "Calcetines", "内衣": "Ropa interior", "帽子": "Sombrero / Gorra",
    "浴帽": "Gorro de ducha", "睡眠帽": "Gorro de dormir", "手套": "Guantes", "一次性手套": "Guantes desechables",
    "棉纱蓝胶手套": "Guantes de algodón con recubrimiento azul", "围巾": "Bufanda", "包": "Bolso", "手提包": "Bolso de mano",
    "手提袋": "Bolsa de mano", "斜挎包": "Bolso bandolera", "化妆包": "Neceser / Bolso de maquillaje",
    "外卖包": "Mochila térmica de reparto", "网纱便携袋": "Bolso portátil de malla", "斜跨冰包": "Bolso térmico bandolera",
    "迷彩冰包": "Bolso térmico camuflado", "双层冰包": "Bolso térmico de doble capa", "背包": "Mochila",
    "背包（小件）": "Mochila (pequeña)", "背包（大件）": "Mochila (grande)", "钱包": "Cartera", "布料": "Tela", "布": "Tela",
    "皮革": "Cuero", "油画布": "Lienzo para pintura", "眼镜": "Gafas / Lentes", "假发": "Peluca",
    "英文发箍": "Diadema con letras", "皇冠头箍": "Diadema de corona", "发梳皇冠头箍": "Diadema de corona con peine",
    "发夹": "Pinzas para el cabello", "发圈": "Colas / Ligas para el cabello", "皮筋": "Ligas para el cabello",
    "手绳": "Pulsera de cuerda", "手链": "Pulsera / Brazalete", "项链": "Collar", "耳环": "Aretes / Pendientes",
    "钥匙扣": "Llavero", "一次性勺子": "Cuchara desechable", "勺子": "Cuchara", "凤尾勺": "Cuchara", "叉子": "Tenedor",
    "大叉": "Tenedor grande", "筷子": "Palillos", "刀": "Cuchillo", "木柄刀": "Cuchillo con mango de madera",
    "6pc牛排刀": "Juego de 6 cuchillos para carne", "打蛋器": "Batidor de huevos", "碗": "Cuenco / Tazón", "盘子": "Plato",
    "杯子": "Vaso", "咖啡杯": "Taza de café", "水杯": "Vaso de agua", "保温瓶": "Termo", "锅": "Olla", "平底锅": "Sartén",
    "餐具": "Cubiertos / Vajilla", "多合一搅拌棒": "Batidora de mano multifunción", "压麦机": "Prensa de granos / avena",
    "折叠桌子": "Mesa plegable", "收纳盒": "Caja organizadora", "分药盒": "Pastillero organizador", "首饰架": "Organizador de joyas",
    "浴帘": "Cortina de baño", "樟脑丸": "Bolitas de naftalina", "仿瓷贴": "Láminas adhesivas tipo cerámica",
    "墙纸自贴": "Papel tapiz autoadhesivo", "毛巾": "Toalla", "纸巾": "Pañuelos / Servilletas de papel", "床单": "Sábana",
    "被子": "Edredón", "枕头": "Almohada", "室内温度计": "Termómetro de interior", "温度计": "Termómetro",
    "遮阳蓬": "Toldo parasol", "瓶装牙签": "Palillos de dientes embotellados", "老鼠药": "Raticida / Veneno para ratones",
    "原色雪糕棒": "Palitos de helado color natural", "彩色雪糕捧": "Palitos de helado de colores", "洗发水": "Champú",
    "发膜": "Mascarilla capilar", "沐浴露": "Gel de baño", "身体乳": "Loción corporal", "香皂": "Jabón",
    "牙刷": "Cepillo de dientes", "牙膏": "Pasta de dientes", "化妆品": "Cosméticos", "化妆刷": "Brochas de maquillaje",
    "网格镜": "Espejo con rejilla", "尖尾梳": "Peine de cola", "宠物梳": "Cepillo para mascotas", "梳": "Peine",
    "口红": "Pintalabios", "面膜": "Mascarilla facial", "面具礼盒装": "Estuche de regalo de mascarillas",
    "护肤品": "Productos para el cuidado de la piel", "美容仪": "Aparato de belleza facial",
    "血压测量仪": "Tensiómetro / Medidor de presión arterial", "树脂牙": "Dientes de resina dental", "显微镜": "Microscopio",
    "金色眉夹": "Pinza de cejas dorada", "眉夹": "Pinza de cejas", "指甲剪": "Cortauñas", "美甲套装": "Kit de manicura",
    "磨脚刷": "Lima para pies", "玩具": "Juguete", "玩具车": "Coche de juguete", "玩具枪": "Pistola de juguete",
    "喷水枪": "Pistola de agua", "喷水抢": "Pistola de agua", "泡泡棒": "Varita de burbujas",
    "玩具枪套": "Funda para pistola de juguete", "玩具摩托车": "Motocicleta de juguete", "儿童电动车": "Coche eléctrico para niños",
    "儿童单车+气球": "Bicicleta infantil + Globos", "仿真换装过家家": "Juguete de vestir muñecas",
    "折叠海洋球池": "Piscina plegable de pelotas", "充气水池": "Piscina inflable", "水汽球": "Globos de agua",
    "长条汽球": "Globos largos para modelar", "气球": "Globos", "汽球": "Globos", "彩虹球": "Pelota arcoíris",
    "仿真蛇": "Serpiente de juguete realista", "仿真蜘蛛": "Araña de juguete realista", "仿真蝎子": "Escorpión de juguete realista",
    "双拼水晶泥": "Slime / Plastilina cristal doble color", "水晶泥": "Slime / Plastilina cristal", "橡胶泥": "Plastilina / Masa moldeable",
    "毛公仔": "Muñeco de peluche", "毛公仔+彩带": "Muñeco de peluche + Cinta", "气球+彩带": "Globos + Cinta",
    "气球光亮剂": "Abrillantador de globos", "皇冠装饰品": "Adornos de corona", "娃娃": "Muñeca",
    "积木": "Bloques de construcción", "拼图": "Rompecabezas", "握力器": "Ejercitador de mano (Hand grip)",
    "钓鱼竿": "Caña de pescar", "路亚轮": "Carrete de pesca", "自行车": "Bicicleta", "单车防尘罩": "Funda guardapolvo para bicicleta",
    "滑板": "Monopatín / Skateboard", "球": "Pelota", "篮球": "Balón de baloncesto", "足球": "Balón de fútbol",
    "帐篷": "Tienda de campaña", "睡袋": "Saco de dormir", "日历": "Calendario", "日曆": "Calendario",
    "万年历": "Calendario perpetuo", "月历": "Calendario mensual", "年历": "Calendario anual", "台历": "Calendario de escritorio",
    "挂历": "Calendario de pared", "日程": "Agenda / Programación", "文具": "Papelería",
    "收银纸": "Rollos de papel térmico para caja registradora", "卷笔刀": "Sacapuntas", "学生剪": "Tijera escolar",
    "闪光粉": "Escarcha / Purpurina", "金粉EVA剪纸": "Goma EVA escarchada", "笔": "Bolígrafo", "圆珠笔": "Bolígrafo",
    "大头笔": "Marcador grueso", "铅笔": "Lápiz", "24色马克笔": "Marcadores de 24 colores", "12色马克笔": "Marcadores de 12 colores",
    "36色马克笔": "Marcadores de 36 colores", "A4板夹": "Tabla sujetapapeles A4 (Clipboard)", "水晶贴纸": "Pegatinas de cristal",
    "笔记本": "Cuaderno", "本子": "Cuaderno", "纸": "Papel", "书": "Libro", "计算器": "Calculadora", "剪刀": "Tijeras",
    "胶水": "Pegamento", "胶带": "Cinta adhesiva", "胶纸": "Cinta adhesiva", "订书机": "Grapadora", "订书钉": "Grapas",
    "字母印章": "Sello de letras", "编码打字机": "Máquina codificadora / fechadora", "离型膜": "Película / Film de liberación DTF",
    "热熔胶粉": "Polvo adhesivo termofusible DTF", "涂料墨水": "Tinta de pigmento textil", "烫画纸": "Papel de transferencia térmica",
    "汽车": "Coche / Automóvil", "汽车配件": "Piezas de repuesto de coche", "雨刮器": "Limpiaparabrisas",
    "单支雨刮器": "Limpiaparabrisas individual", "雨刮器配件": "Accesorios de limpiaparabrisas",
    "油量传感器套装": "Kit de sensor de nivel de combustible", "脚踏": "Pedal / Reposapiés", "平衡杆": "Barra estabilizadora",
    "镀铬拖车连接器": "Conector de remolque cromado", "皮卡三开门后盖": "Tapa trasera de 3 puertas para camioneta Pick-up",
    "汽车音响改装网": "Rejilla para adaptación de audio automotriz", "拖车臂套装": "Kit de brazo de remolque",
    "拖车臂": "Brazo de remolque", "摩托车": "Motocicleta", "摩托车刹车块": "Pastillas de freno de motocicleta",
    "摩托车排气管消音器": "Silenciador de escape para motocicleta", "前叉杯": "Protector de horquilla delantera",
    "头盔-909": "Casco modelo 909", "头盔-911": "Casco modelo 911", "头盔-905": "Casco modelo 905", "轮胎": "Neumático",
    "轮毂配重块": "Contrapeso de balanceo para ruedas", "尾标装饰贴": "Emblema adhesivo decorativo trasero",
    "机油": "Aceite de motor", "刹车": "Freno", "刹车片": "Pastillas de freno", "电机": "Motor eléctrico", "马达": "Motor",
    "发动机": "Motor de combustión", "钢": "Acero", "铁": "Hierro", "铜": "Cobre", "铝": "Aluminio",
    "不锈钢": "Acero inoxidable", "木": "Madera", "木材": "Madera", "玻璃": "Vidrio", "花蕊玻璃珠": "Canicas de vidrio",
    "陶瓷": "Cerámica", "纸箱": "Caja de cartón", "箱子": "Caja", "包装": "Embalaje", "包装纸": "Papel de regalo / envolver",
    "包装袋": "Bolsas de empaque", "封口膜": "Film de sellado", "礼品袋": "Bolsa de regalo", "塑料礼品袋": "Bolsa plástica de regalo",
    "礼物盒": "Caja de regalo", "三星包装盒": "Caja de empaque Samsung", "苹果包装盒": "Caja de empaque Apple",
    "缠绕膜": "Plástico film estirable (Envoplast)", "密封袋": "Bolsa hermética", "杂货": "Artículos varios / Mercancía surtida",
    "食品": "Alimentos / Comestibles", "酒": "Licor / Bebida alcohólica", "标签": "Etiqueta", "贴纸": "Pegatinas",
}

RESPUESTAS_ERROR_API = {
    "please select two languages", "invalid input", "no translation available",
    "mymemory warning", "you used all available",
}
CHINO_CALENDARIO = ("日历", "日曆", "万年历", "月历", "年历", "台历", "挂历", "日程")


def _normalizar_texto(text: Any) -> str:
    return " ".join(str(text).replace("\n", " ").split()).strip()


def _tiene_chino(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in (text or ""))


def _parse_json_object(content: str) -> dict:
    """Extrae un objeto JSON de la respuesta, tolerando ```json ... ```."""
    s = (content or "").strip()
    if s.startswith("```"):
        lineas = s.splitlines()
        if lineas and lineas[0].startswith("```"):
            lineas = lineas[1:]
        if lineas and lineas[-1].strip().startswith("```"):
            lineas = lineas[:-1]
        s = "\n".join(lineas).strip()
    try:
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else {}
    except json.JSONDecodeError:
        ini, fin = s.find("{"), s.rfind("}")
        if ini >= 0 and fin > ini:
            try:
                obj = json.loads(s[ini:fin + 1])
                return obj if isinstance(obj, dict) else {}
            except json.JSONDecodeError:
                pass
    return {}


def _enmascarar_telefonos(texto: str) -> tuple[str, dict[str, str]]:
    """Sustituye teléfonos por placeholders antes de enviarlos a la API."""
    mapa: dict[str, str] = {}
    contador = 0

    def _repl(m):
        nonlocal contador
        contador += 1
        ph = f"⟦TEL{contador}⟧"
        mapa[ph] = m.group(0)
        return ph

    return re.sub(r"0\d{3}[-\s]?\d{7,8}", _repl, texto), mapa


def _restaurar_telefonos(texto: str, mapa: dict[str, str]) -> str:
    for ph, tel in mapa.items():
        if ph in texto:
            texto = texto.replace(ph, tel)
            continue
        m_idx = re.search(r"TEL(\d+)", ph)
        if m_idx:
            num_id = m_idx.group(1)
            patron_deg = re.compile(
                rf"(?:⟦\s*TEL\s*{num_id}\s*⟧|\[\s*TEL\s*{num_id}\s*\]|\(\s*TEL\s*{num_id}\s*\)|\{{\s*TEL\s*{num_id}\s*\}}|\bTEL\s*{num_id}\b)",
                re.IGNORECASE,
            )
            if patron_deg.search(texto):
                texto = patron_deg.sub(lambda _m, t=tel: t, texto, count=1)
                continue
        texto = f"{texto} ({tel})"
    return texto


def _construir_lotes(textos: list[str]):
    lote: list[str] = []
    chars = 0
    for t in textos:
        if lote and (len(lote) >= DEEPSEEK_MAX_ITEMS or chars + len(t) > DEEPSEEK_MAX_CHARS):
            yield lote
            lote, chars = [], 0
        lote.append(t)
        chars += len(t)
    if lote:
        yield lote


_DEEPSEEK_SYSTEM_PROMPT = """Eres un traductor técnico especializado en manifiestos de carga China → Venezuela.
Traduce del chino al español los valores del objeto JSON que recibirás.
Reglas obligatorias:
- Devuelve SOLO un objeto JSON válido, sin markdown, sin explicaciones ni texto adicional.
- Conserva exactamente las mismas claves que recibiste.
- Conserva códigos, modelos, números, medidas, unidades y marcas tal cual.
- Traduce nombres de productos y notas logísticas.
- Si un texto ya está en español/inglés o es un código, devuélvelo igual.
- No inventes datos, no añadas comentarios y no cambies el sentido.
- Los placeholders ⟦TEL1⟧, ⟦TEL2⟧, etc. deben conservarse exactamente igual."""


class Translator:
    """Traductor por lotes: diccionario local → caché → DeepSeek → MyMemory."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        cache_path: str = TRADUCCIONES_CACHE_PATH,
        log_fn: Optional[Callable[[str], None]] = None,
    ):
        raw_key = (api_key or os.getenv(DEEPSEEK_API_KEY_ENV) or "").strip()
        if set(raw_key) == {"*"} or raw_key == _DEEPSEEK_PLACEHOLDER:
            raw_key = ""
        self.api_key = raw_key
        self.cache_path = cache_path
        self.log_fn = log_fn
        self._pre: dict[str, tuple[str, str, Optional[str]]] = {}
        self._cache: dict[str, dict] = {}
        self._cache_dirty = False
        self._deepseek_disabled = (not bool(self.api_key)) or (requests is None)
        self._usar_thinking_disabled = True
        self._usar_json_mode = True
        self._ultimo_finish_reason: Optional[str] = None
        self._ultimo_error_deepseek: Optional[str] = None
        self._cancel_event: Optional[threading.Event] = None
        self._cargar_cache()
        if requests is None and self.api_key:
            self._log(
                "<span style='color:#facc15;'>⚠️ Paquete 'requests' no instalado. "
                "DeepSeek deshabilitado; se usará diccionario/caché.</span>"
            )
        elif not self.api_key:
            self._log(
                "<span style='color:#facc15;'>⚠️ DeepSeek sin API key "
                "(DEEPSEEK_API_KEY o campo de la GUI). Se usará diccionario/MyMemory.</span>"
            )

    def _log(self, msg: str) -> None:
        if self.log_fn:
            self.log_fn(msg)

    def _dormir_cancelable(self, segundos: float) -> None:
        restante = max(0.0, float(segundos))
        while restante > 0:
            _check_cancel(self._cancel_event)
            tramo = min(0.2, restante)
            time.sleep(tramo)
            restante -= tramo
        _check_cancel(self._cancel_event)

    @staticmethod
    def _cache_key_agnostic(texto: str) -> str:
        return hashlib.sha256(texto.encode("utf-8")).hexdigest()

    @staticmethod
    def _cache_key_model(texto: str, modelo: str) -> str:
        raw = f"{modelo}|{texto}".encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    def _cache_key(self, texto: str) -> str:
        return self._cache_key_model(texto, DEEPSEEK_MODEL)

    def _cargar_cache(self) -> None:
        try:
            with open(self.cache_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                self._cache = data
        except FileNotFoundError:
            self._cache = {}
        except Exception as e:
            self._cache = {}
            self._log(f"<span style='color:#facc15;'>⚠️ Caché de traducciones ilegible: {html.escape(str(e))}</span>")

    def _guardar_cache(self) -> None:
        if not self._cache_dirty:
            return
        try:
            tmp = f"{self.cache_path}.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._cache, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.cache_path)
            self._cache_dirty = False
        except OSError as e:
            self._log(f"<span style='color:#facc15;'>⚠️ No se pudo guardar la caché de traducciones: {html.escape(str(e))}</span>")

    def _cache_get(self, texto: str) -> Optional[str]:
        candidatos = [
            self._cache_key_agnostic(texto),
            self._cache_key_model(texto, DEEPSEEK_MODEL),
        ]
        for alt in ("deepseek-chat", "deepseek-flash", "deepseek-reasoner"):
            if alt != DEEPSEEK_MODEL:
                candidatos.append(self._cache_key_model(texto, alt))
        for k in candidatos:
            item = self._cache.get(k)
            if isinstance(item, dict):
                val = item.get("t")
                if isinstance(val, str) and val.strip():
                    return val
        return None

    def _cache_set(self, texto: str, traduccion: str, fuente: str) -> None:
        if fuente == "MyMemory":
            clave = self._cache_key_agnostic(texto)
            modelo_reg = None
        else:
            clave = self._cache_key_model(texto, DEEPSEEK_MODEL)
            modelo_reg = DEEPSEEK_MODEL
        self._cache[clave] = {
            "t": traduccion, "s": fuente, "modelo": modelo_reg,
        }
        self._cache_dirty = True

    def _traducir_diccionario(self, src: str) -> Optional[tuple[str, str]]:
        if src in DICCIONARIO_CHINO_ES:
            return DICCIONARIO_CHINO_ES[src], "Diccionario Local"

        for chino, esp in sorted(DICCIONARIO_CHINO_ES.items(), key=lambda x: len(x[0]), reverse=True):
            if len(chino) < 2:
                continue
            if chino in src:
                resto = src.replace(chino, "").strip()
                if not resto or not _tiene_chino(resto):
                    return f"{esp} {resto}".strip(), "Diccionario Local"
                if len(resto) >= 2 and resto in DICCIONARIO_CHINO_ES:
                    return f"{esp} ({DICCIONARIO_CHINO_ES[resto]})", "Diccionario Local"
        return None

    def _llamar_deepseek(self, textos: list[str]) -> dict[str, str]:
        if requests is None:
            raise RuntimeError("Paquete 'requests' no instalado")
        if not textos:
            return {}
        self._ultimo_finish_reason = None
        ids = {f"t{i:04d}": t for i, t in enumerate(textos, 1)}
        payload_texts: dict[str, str] = {}
        mascaras: dict[str, dict[str, str]] = {}
        for tid, texto in ids.items():
            enmascarado, mapa = _enmascarar_telefonos(texto)
            payload_texts[tid] = enmascarado
            mascaras[tid] = mapa

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        base_payload = {
            "model": DEEPSEEK_MODEL,
            "temperature": 0,
            "max_tokens": 8192,
            "stream": False,
            "messages": [
                {"role": "system", "content": _DEEPSEEK_SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps(payload_texts, ensure_ascii=False)},
            ],
        }

        timeout_req = (min(DEEPSEEK_CONNECT_TIMEOUT, DEEPSEEK_TIMEOUT), DEEPSEEK_TIMEOUT)
        ultimo_error = None
        intento = 0
        while intento <= DEEPSEEK_MAX_RETRIES:
            _check_cancel(self._cancel_event)
            payload = dict(base_payload)
            if self._usar_thinking_disabled:
                payload["thinking"] = {"type": "disabled"}
            if self._usar_json_mode:
                payload["response_format"] = {"type": "json_object"}
            try:
                resp = requests.post(
                    DEEPSEEK_API_URL, headers=headers, json=payload, timeout=timeout_req
                )
                resp_text = getattr(resp, "text", None)
                resp_preview = (str(resp_text) if resp_text is not None else "")[:200]
                if resp.status_code in (401, 402, 403):
                    self._deepseek_disabled = True
                    err_auth = f"HTTP {resp.status_code}: {resp_preview}"
                    self._ultimo_error_deepseek = err_auth
                    raise RuntimeError(err_auth)
                if resp.status_code == 400:
                    resp_lower = resp_preview.lower()
                    ultimo_error = f"HTTP 400: {resp_preview}"
                    if self._usar_json_mode and "response_format" in resp_lower and "thinking" not in resp_lower:
                        self._usar_json_mode = False
                        continue
                    if self._usar_thinking_disabled:
                        self._usar_thinking_disabled = False
                        continue
                    if self._usar_json_mode:
                        # Algunos modelos/proxies no aceptan response_format; reintentar sin él.
                        self._usar_json_mode = False
                        continue
                    raise RuntimeError(ultimo_error)
                if resp.status_code == 429:
                    ultimo_error = f"HTTP 429: {resp_preview}" if resp_preview else "HTTP 429"
                    self._ultimo_error_deepseek = ultimo_error
                    if intento < DEEPSEEK_MAX_RETRIES and not self._deepseek_disabled:
                        hdrs = getattr(resp, "headers", None) or {}
                        retry_after_raw = str(hdrs.get("Retry-After") or "").strip()
                        espera = 2.0 * (intento + 1)
                        if retry_after_raw:
                            try:
                                espera = max(1.0, min(30.0, float(retry_after_raw)))
                            except ValueError:
                                pass
                        self._log(
                            f"&nbsp;&nbsp;<span style='color:#facc15;'>⏳ DeepSeek rate limit (HTTP 429); "
                            f"reintentando en {espera:.1f}s ({intento + 1}/{DEEPSEEK_MAX_RETRIES})...</span>"
                        )
                        self._dormir_cancelable(espera)
                        intento += 1
                        continue
                    break
                if resp.status_code >= 500:
                    raise RuntimeError(f"HTTP {resp.status_code}: {resp_preview}" if resp_preview else f"HTTP {resp.status_code}")
                if resp.status_code != 200:
                    raise RuntimeError(f"HTTP {resp.status_code}: {resp_preview}")

                if resp_text is not None and not str(resp_text).strip():
                    raise RuntimeError("respuesta vacía (conexión cerrada por el servidor)")

                data = resp.json()
                choices = data.get("choices") if isinstance(data, dict) else None
                if not isinstance(choices, list) or not choices:
                    raise RuntimeError("respuesta sin choices válidos")
                choice = choices[0] or {}
                finish_reason = choice.get("finish_reason")
                self._ultimo_finish_reason = finish_reason
                message = choice.get("message") or {}
                content = message.get("content") or ""
                parsed = _parse_json_object(content)
                if not parsed:
                    if finish_reason == "length":
                        if not content.strip() and message.get("reasoning_content"):
                            ultimo_error = (
                                "max_tokens agotado en razonamiento sin devolver JSON (finish_reason=length)"
                            )
                        else:
                            ultimo_error = "respuesta truncada por max_tokens (finish_reason=length)"
                        self._ultimo_error_deepseek = ultimo_error
                        if len(textos) > 1:
                            break
                        raise RuntimeError(ultimo_error)
                    raise RuntimeError("respuesta sin objeto JSON")
                out: dict[str, str] = {}
                for tid, texto in ids.items():
                    val = parsed.get(tid)
                    if isinstance(val, str) and val.strip():
                        out[texto] = _restaurar_telefonos(val.strip(), mascaras[tid])
                if out:
                    return out
                raise RuntimeError("respuesta sin traducciones válidas")
            except ProcesoCanceladoError:
                raise
            except Exception as e:
                ultimo_error = f"{type(e).__name__}: {e}"
                self._ultimo_error_deepseek = ultimo_error
                if intento < DEEPSEEK_MAX_RETRIES and not self._deepseek_disabled:
                    espera = 2.0 * (intento + 1)
                    self._log(
                        f"&nbsp;&nbsp;<span style='color:#facc15;'>⏳ Reintento DeepSeek {intento + 1}/{DEEPSEEK_MAX_RETRIES} "
                        f"en {espera:.0f}s ({html.escape(str(e)[:120])})...</span>"
                    )
                    self._dormir_cancelable(espera)
                    intento += 1
                    continue
                break
        self._ultimo_error_deepseek = ultimo_error
        raise RuntimeError(f"DeepSeek no disponible: {ultimo_error}")

    def _traducir_mymemory(self, src: str) -> Optional[str]:
        if not _MYMEMORY_AVAILABLE:
            return None
        for intento in range(TRANSLATE_MAX_RETRIES):
            _check_cancel(self._cancel_event)
            try:
                mm_client = MyMemoryTranslator(source="zh-CN", target="es-ES", email="logistica@wms.com")
                result = mm_client.translate(src)
                if self._valido(result, src):
                    return result.strip()
            except Exception:
                self._dormir_cancelable(0.2 * (intento + 1))
        return None

    def _traducir_lote_con_division(self, lote: list[str], profundidad: int = 0) -> dict[str, str]:
        _check_cancel(self._cancel_event)
        if self._deepseek_disabled or not lote:
            return {}
        try:
            res = self._llamar_deepseek(lote)
            validas = {src: trad for src, trad in res.items() if self._valido(trad, src)}
            faltantes = [t for t in lote if t not in validas]
            if faltantes and not self._deepseek_disabled and profundidad < 4:
                if len(faltantes) < len(lote):
                    truncado = self._ultimo_finish_reason == "length"
                    motivo = " (respuesta truncada por límite de tokens)" if truncado else ""
                    self._log(
                        f"&nbsp;&nbsp;<span style='color:#facc15;'>⚠️ DeepSeek devolvió "
                        f"{len(validas)}/{len(lote)} traducciones{motivo}; "
                        f"reintentando {len(faltantes)} faltante(s)...</span>"
                    )
                    if truncado and len(faltantes) > 1:
                        mitad = len(faltantes) // 2
                        for idx_sub, sublote in enumerate((faltantes[:mitad], faltantes[mitad:]), 1):
                            if not sublote or self._deepseek_disabled:
                                continue
                            try:
                                validas.update(self._traducir_lote_con_division(sublote, profundidad + 1))
                            except ProcesoCanceladoError:
                                raise
                            except Exception as sub_err:
                                self._log(
                                    f"&nbsp;&nbsp;<span style='color:#f87171;'>⚠️ Sublote faltante {idx_sub}/2 "
                                    f"({len(sublote)} ítems) falló: {html.escape(str(sub_err))}</span>"
                                )
                    else:
                        try:
                            validas.update(self._traducir_lote_con_division(faltantes, profundidad + 1))
                        except ProcesoCanceladoError:
                            raise
                        except Exception as sub_err:
                            self._log(
                                f"&nbsp;&nbsp;<span style='color:#f87171;'>⚠️ Reintento de {len(faltantes)} faltante(s) "
                                f"falló: {html.escape(str(sub_err))}</span>"
                            )
                elif len(lote) > 1:
                    mitad = len(lote) // 2
                    self._log(
                        f"&nbsp;&nbsp;<span style='color:#facc15;'>⚠️ DeepSeek devolvió traducciones inválidas para "
                        f"{len(lote)}/{len(lote)} ítems; dividiendo lote ({mitad} + {len(lote) - mitad})...</span>"
                    )
                    for idx_sub, sublote in enumerate((lote[:mitad], lote[mitad:]), 1):
                        if not sublote or self._deepseek_disabled:
                            continue
                        try:
                            validas.update(self._traducir_lote_con_division(sublote, profundidad + 1))
                        except ProcesoCanceladoError:
                            raise
                        except Exception as sub_err:
                            self._log(
                                f"&nbsp;&nbsp;<span style='color:#f87171;'>⚠️ Sublote {idx_sub}/2 "
                                f"({len(sublote)} ítems) falló: {html.escape(str(sub_err))}</span>"
                            )
            return validas
        except ProcesoCanceladoError:
            raise
        except Exception as err:
            if not self._deepseek_disabled and len(lote) > 1 and profundidad < 4:
                mitad = len(lote) // 2
                self._log(
                    f"&nbsp;&nbsp;<span style='color:#facc15;'>⚠️ Lote de {len(lote)} ítems falló "
                    f"({html.escape(str(err))}); dividiendo en sublotes ({mitad} + {len(lote) - mitad})...</span>"
                )
                combinado: dict[str, str] = {}
                for idx_sub, sublote in enumerate((lote[:mitad], lote[mitad:]), 1):
                    if not sublote or self._deepseek_disabled:
                        continue
                    try:
                        combinado.update(self._traducir_lote_con_division(sublote, profundidad + 1))
                    except ProcesoCanceladoError:
                        raise
                    except Exception as sub_err:
                        self._log(
                            f"&nbsp;&nbsp;<span style='color:#f87171;'>❌ Sublote {idx_sub}/2 "
                            f"({len(sublote)} ítems) falló: {html.escape(str(sub_err))}</span>"
                        )
                if combinado:
                    return combinado
            raise err

    def translate_batch(
        self, textos, cancel_event: Optional[threading.Event] = None,
    ) -> dict[str, tuple[str, str, Optional[str]]]:
        """Traduce todas las cadenas únicas en lotes acotados (con división automática si falla)."""
        prev_cancel = self._cancel_event
        self._cancel_event = cancel_event
        self._ultimo_error_deepseek = None
        try:
            _check_cancel(cancel_event)
            normalizados = {_normalizar_texto(t) for t in textos if _normalizar_texto(t)}
            resultados: dict[str, tuple[str, str, Optional[str]]] = {}
            pendientes: list[str] = []

            for src in sorted(normalizados):
                if not _tiene_chino(src):
                    resultados[src] = (src, "Sin traducir (Original)", None)
                    continue
                dic = self._traducir_diccionario(src)
                if dic:
                    resultados[src] = (dic[0], dic[1], None)
                    continue
                cacheado = self._cache_get(src)
                if cacheado:
                    resultados[src] = (cacheado, "Caché local", None)
                    continue
                pendientes.append(src)

            if pendientes and not self._deepseek_disabled:
                lotes = list(_construir_lotes(pendientes))
                self._log(
                    f"<br><b>🌐 [TRADUCCIÓN] DeepSeek ({html.escape(DEEPSEEK_MODEL)}):</b> {len(pendientes)} cadenas únicas "
                    f"en <b>{len(lotes)} lote(s)</b> (máx. {DEEPSEEK_MAX_ITEMS} ítems / "
                    f"{DEEPSEEK_MAX_CHARS} caracteres, espera hasta {DEEPSEEK_TIMEOUT}s/solicitud)."
                )
                for idx, lote in enumerate(lotes, 1):
                    _check_cancel(cancel_event)
                    if self._deepseek_disabled:
                        break
                    t0 = time.monotonic()
                    try:
                        self._log(
                            f"&nbsp;&nbsp;⏳ Lote {idx}/{len(lotes)}: esperando respuesta de DeepSeek ({len(lote)} cadenas)..."
                        )
                        res = self._traducir_lote_con_division(lote)
                        guardadas = 0
                        for src, trad in res.items():
                            if self._valido(trad, src):
                                resultados[src] = (trad, "DeepSeek", None)
                                self._cache_set(src, trad, "DeepSeek")
                                guardadas += 1
                        dt = time.monotonic() - t0
                        color_res = "#4ade80" if guardadas == len(lote) else "#facc15"
                        icono_res = "✅" if guardadas == len(lote) else "⚠️"
                        self._log(
                            f"&nbsp;&nbsp;<span style='color:{color_res};'>{icono_res} Lote {idx}/{len(lotes)}: "
                            f"{guardadas}/{len(lote)} traducidas por DeepSeek ({dt:.1f}s).</span>"
                        )
                    except ProcesoCanceladoError:
                        raise
                    except Exception as e:
                        dt = time.monotonic() - t0
                        self._log(
                            f"&nbsp;&nbsp;<span style='color:#f87171;'>❌ Lote {idx}/{len(lotes)} falló ({dt:.1f}s): "
                            f"{html.escape(str(e))}</span>"
                        )

            # Fallback para lo que DeepSeek no tradujo
            faltan_fallback = [s for s in pendientes if s not in resultados]
            if faltan_fallback:
                self._log(
                    f"&nbsp;&nbsp;<span style='color:#facc15;'>🔄 Respaldo MyMemory para {len(faltan_fallback)} cadena(s) "
                    f"no resuelta(s) por DeepSeek...</span>"
                )
                motivo_ds = (
                    "Sin API key de DeepSeek"
                    if not self.api_key
                    else (
                        "Paquete 'requests' no instalado"
                        if requests is None
                        else (self._ultimo_error_deepseek or "DeepSeek no devolvió traducción válida")
                    )
                )
                for src in faltan_fallback:
                    _check_cancel(cancel_event)
                    mym = self._traducir_mymemory(src)
                    if mym:
                        resultados[src] = (mym, "MyMemory", None)
                        self._cache_set(src, mym, "MyMemory")
                    else:
                        resultados[src] = (
                            src, "Sin traducir (Original)", f"{motivo_ds} (MyMemory tampoco disponible)"
                        )

            self._pre.update(resultados)
            self._guardar_cache()

            conteo: dict[str, int] = {}
            for _t, fuente, _e in resultados.values():
                conteo[fuente] = conteo.get(fuente, 0) + 1
            resumen = " │ ".join(f"{html.escape(k)}: {v}" for k, v in sorted(conteo.items()))
            self._log(f"<b>🏁 Resumen traducción:</b> {resumen}")
            return resultados
        finally:
            self._cancel_event = prev_cancel

    def translate_with_source(self, text: str) -> tuple[str, str, Optional[str]]:
        if not text or not str(text).strip():
            return text or "", "Vacío", None
        src = _normalizar_texto(text)
        if src in self._pre:
            return self._pre[src]

        dic = self._traducir_diccionario(src)
        if dic:
            return dic[0], dic[1], None

        cacheado = self._cache_get(src)
        if cacheado:
            return cacheado, "Caché local", None

        if not _tiene_chino(src):
            return src, "Sin traducir (Original)", None

        mym = self._traducir_mymemory(src)
        if mym:
            self._cache_set(src, mym, "MyMemory")
            self._guardar_cache()
            return mym, "MyMemory", None

        return src, "Sin traducir (Original)", "No incluido en el lote DeepSeek"

    def translate(self, text: str) -> str:
        trad, _, _ = self.translate_with_source(text)
        return trad

    @staticmethod
    def _valido(t: str, original: str) -> bool:
        if not t or not isinstance(t, str):
            return False
        s = t.strip()
        if not s:
            return False
        if s == original.strip():
            # Un código o texto sin chino puede quedarse igual; un texto chino no.
            return not _tiene_chino(original)
        low = s.lower()
        if low in ("calendario", "calendar"):
            return any(kw in original for kw in CHINO_CALENDARIO)
        for err in RESPUESTAS_ERROR_API:
            if err in low:
                return False
        return not any(m in low for m in ("error 500", "that's an error", "quota", "please try again"))


# ═══════════════════════════════════════════════════════════════════
#  EXTRACTOR Y TRADUCTOR AUTOMÁTICO DE NOTAS DE OBSERVACIÓN
# ═══════════════════════════════════════════════════════════════════
def traducir_nota_logistica(nota_raw: str, translator: Optional[Translator] = None) -> str:
    limpia = " ".join(nota_raw.replace("\n", " ").split()).strip()
    if not limpia:
        return ""
    if not any("\u4e00" <= ch <= "\u9fff" for ch in limpia):
        if limpia.upper() in DESTINOS_VENEZUELA or any(c in limpia.upper() for c in DESTINOS_VENEZUELA):
            return f"Destino: {limpia}"
        return f"Ref: {limpia}"

    # Si la nota completa ya viene del lote DeepSeek/caché, usarla directamente.
    if translator is not None:
        trad_nota, fuente_nota, _err = translator.translate_with_source(limpia)
        if (trad_nota and trad_nota.strip()
                and trad_nota.strip() != limpia
                and fuente_nota != "Sin traducir (Original)"):
            return f"{trad_nota.strip()} [{limpia}]"

    s = limpia
    s = re.sub(r"注意\s*收到货通知", "Atención: Avisar al recibir la mercancía", s)
    s = re.sub(r"收到货通知|到货通知", "Avisar al recibir la mercancía", s)
    s = re.sub(r"另外请车送过去|请车送过去|请车送", "Contratar transporte para enviarlo", s)
    s = re.sub(r"票包含余货\s*(\d+)\s*件已开", r"Factura emitida incluye \1 cajas restantes", s)
    s = re.sub(r"票已开\s*等一起送", "Factura emitida, esperar para entregar todo junto", s)
    s = re.sub(r"到货先不要送|先不要送", "Al llegar la mercancía, NO entregar todavía", s)
    s = re.sub(r"票在上柜", "Factura registrada en el contenedor anterior", s)
    s = re.sub(r"上柜装了?\s*(\d+)\s*件", r"Contenedor anterior cargó \1 cajas", s)
    s = re.sub(r"余货\s*(\d+)\s*件在?\s*(\d+)\s*柜", r"Restan \1 cajas en Cont. \2", s)
    s = re.sub(r"余货\s*(\d+)\s*柜\s*(\d+)\s*件", r"Restan \2 cajas en Cont. \1", s)
    s = re.sub(r"(\d+)\s*柜装了?\s*(\d+)\s*件", r"Cont. \1 lleva \2 cajas", s)
    s = re.sub(r"(\d+)\s*柜装了?\s*(\d+)\s*卷", r"Cont. \1 lleva \2 rollo(s)/bobina(s)", s)
    s = re.sub(r"备注分开装柜", "Nota: Carga dividida en contenedores", s)
    s = re.sub(r"分开装柜|分开装", "Carga dividida en contenedores", s)
    s = re.sub(r"合共\s*(\d+)\s*件?", r"(Total \1 cajas)", s)
    s = re.sub(r"共\s*(\d+)\s*件", r"(Total \1 cajas)", s)
    s = re.sub(r"合?共\s*(\d+)\s*卷", r"(Total \1 rollos/bobinas)", s)
    s = re.sub(r"已开票\s*(\d+)\s*件", r"Ya facturadas \1 cajas", s)
    s = re.sub(r"余货\s*(\d+)\s*件", r"Restan \1 cajas", s)
    s = re.sub(r"余货\s*(\d+)\s*卷", r"Restan \1 rollos/bobinas", s)
    s = (
        s.replace("备注", "Nota: ").replace("注意", "Atención: ")
        .replace("另外", "Además, ").replace("余货", "Mercancía restante")
        .replace("。 ", ". ").replace("。", ". ")
    )

    if any("\u4e00" <= ch <= "\u9fff" for ch in s) and translator is not None:
        def _trad_frag(match):
            frag = match.group(0)
            t_f = translator.translate(frag)
            return f" {t_f} " if t_f else frag
        s = re.sub(r"[\u4e00-\u9fff]+", _trad_frag, s)

    s = " ".join(s.split()).strip(" .,-")
    return f"{s} [{limpia}]" if s != limpia else limpia


def extraer_notas_de_fila(
    row: tuple, es_fila_cierre: bool, en_medio_de_bloque: bool,
    cliente_nombre_actual: str, cliente_codigo_actual: str,
    col_desc: int, col_inv_dinamica: Optional[int], inv_col_actual: Optional[int],
) -> list[str]:
    notas_halladas = []
    val_1_str = str(row[1]).strip() if len(row) > 1 and row[1] is not None else ""
    tiene_codigo_no_en_col1 = bool(re.search(r"(NO|N[°º])", val_1_str.upper())) and not es_texto_nota_operativa(val_1_str)

    for c_idx in (0, 1):
        if c_idx < len(row) and row[c_idx] is not None:
            val = str(row[c_idx]).strip()
            if not val or val.lower() in ("nan", "none"):
                continue
            if any(k in val for k in ("柜号", "单号", "产品", "客户编号")):
                continue
            if val.upper() in ((cliente_nombre_actual or "").upper(), (cliente_codigo_actual or "").upper()):
                continue
            if c_idx == 1 and tiene_codigo_no_en_col1:
                continue
            if c_idx == 0 and tiene_codigo_no_en_col1 and not es_texto_nota_operativa(val):
                continue
            if es_texto_nota_operativa(val) or (en_medio_de_bloque and not tiene_codigo_no_en_col1):
                notas_halladas.append(val)

    # 0) Notas escritas en la propia columna de descripción (fila de cierre).
    if 0 <= col_desc < len(row) and row[col_desc] is not None:
        val_desc = str(row[col_desc]).strip()
        if val_desc and val_desc.lower() not in ("nan", "none"):
            es_tel_desc = bool(re.search(r"0\d{3}[-\s]?\d{7,8}", val_desc))
            es_codigo_desc = bool(_PREFIJO_FACTURA_RE.match(val_desc))
            if (not es_tel_desc and not es_codigo_desc
                    and es_descripcion_no_item(val_desc, row)
                    and val_desc not in notas_halladas):
                notas_halladas.append(val_desc)

    if col_desc != 2 and len(row) > 2 and row[2] is not None:
        val_2 = str(row[2]).strip()
        if val_2 and val_2.lower() != "nan":
            es_tel = bool(re.search(r"0\d{3}[-\s]?\d{7,8}", val_2))
            es_fecha = bool(re.search(r"\d{2,4}[./-]\d{1,2}[./-]\d{1,2}日?", val_2))
            es_serial = bool(detectar_serial_contenedor((val_2,)))
            if not es_tel and not es_fecha and not es_serial:
                if es_texto_nota_operativa(val_2) or (not es_fila_cierre and re.match(r"^[A-Za-zÁÉÍÓÚÑáéíóúñ\s]{3,25}$", val_2)):
                    if val_2 not in notas_halladas:
                        notas_halladas.append(val_2)

    inicio_derecha = (inv_col_actual + 1) if inv_col_actual is not None else (col_inv_dinamica or 15)
    for c_idx in range(max(14, inicio_derecha), len(row)):
        if c_idx == inv_col_actual or row[c_idx] is None:
            continue
        val = row[c_idx]
        s = str(val).strip()
        if not s or s in ("已送", "nan", "None") or limpiar_numero_factura(s):
            continue
        if re.match(r"^\d+(?:[.,]\d+)?\s*立方$", s) or isinstance(val, (int, float)) or re.match(r"^\d+(?:[.,]\d+)?$", s):
            continue
        notas_halladas.append(s)

    return notas_halladas


# ═══════════════════════════════════════════════════════════════════
#  1. OCR HIPER-PRECISO PARA FOTOS DEL EXCEL (100% FIEL A VERSIÓN 3 PM)
# ═══════════════════════════════════════════════════════════════════
def _generar_variantes(img):
    variantes = []
    w, h = img.size
    crop_std = img.crop((int(w * 0.35), 0, w, int(h * 0.30)))
    variantes.append(("std", crop_std))

    crop_wide = img.crop((int(w * 0.20), 0, w, int(h * 0.35)))
    variantes.append(("wide", crop_wide))

    gray = crop_std.convert("L")
    gray_auto = ImageOps.autocontrast(gray, cutoff=2)
    variantes.append(("gray_auto", gray_auto))

    enhancer = ImageEnhance.Contrast(gray_auto)
    variantes.append(("high_contrast", enhancer.enhance(2.8)))

    bw = gray_auto.point(lambda p: 255 if p > 140 else 0, mode="1").convert("L")
    variantes.append(("binary", bw))

    variantes.append(("inverted", ImageOps.invert(gray_auto)))

    if _HAS_IMAGEFILTER:
        sharp = crop_std.filter(ImageFilter.SHARPEN).filter(ImageFilter.SHARPEN)
        variantes.append(("sharp", sharp))

    return variantes


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    if abs(len(a) - len(b)) > 2:
        return 99
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
        prev = cur
    return prev[-1]


def _obtener_texto_ocr(image_bytes: bytes) -> list[str]:
    if not _OCR_AVAILABLE:
        return []
    try:
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(image_bytes)))
        if img.width < 1800:
            ratio = 1800 / max(1, img.width)
            img = img.resize((1800, max(1, int(img.height * ratio))), Image.Resampling.LANCZOS)

        variantes = _generar_variantes(img)
        psms = ("--psm 6", "--psm 7", "--psm 11")

        textos = []
        for _nombre, v in variantes:
            for psm in psms:
                try:
                    t = pytesseract.image_to_string(v, config=f"{psm} {_TESSERACT_WHITELIST}", timeout=3)
                    if t and t.strip():
                        textos.append(t)
                except Exception:
                    continue
        return textos
    except Exception:
        return []


def leer_numero_ocr_detallado_con_angulo(
    image_bytes: bytes,
    cierres_esperados: Optional[list[str]] = None,
    *,
    usar_respaldo_camscanner: bool = True,
    enderezar_camscanner: bool = True,
    intensidad_camscanner: int = ESCANEO_INTENSIDAD_DEFAULT,
) -> tuple[Optional[str], Optional[str], str, int]:
    if not _OCR_AVAILABLE:
        return None, None, "SIN_OCR", 0
    try:
        def _respaldo_multi_orientacion() -> Optional[tuple[Optional[str], Optional[str], str, int]]:
            if not cierres_esperados:
                return None
            num_pdf, crudo_pdf, met_pdf, ang_pdf = leer_numero_ocr_pdf_con_angulo(
                image_bytes, cierres_esperados=cierres_esperados
            )
            if num_pdf and ("EXACTO" in met_pdf or "CORREGIDO" in met_pdf):
                return num_pdf, crudo_pdf, met_pdf, ang_pdf
            return None

        def _respaldo_camscanner() -> Optional[tuple[Optional[str], Optional[str], str, int]]:
            if not (cierres_esperados and usar_respaldo_camscanner and _HAS_CV2):
                return None
            bytes_cs, _ = procesar_camscanner(
                image_bytes,
                modo="color",
                enderezar=enderezar_camscanner,
                intensidad=intensidad_camscanner,
                formato_salida=".jpg",
                calidad_jpg=90,
            )
            if not bytes_cs:
                return None
            num_cs, crudo_cs, met_cs, ang_cs = leer_numero_ocr_pdf_con_angulo(
                bytes_cs, cierres_esperados=cierres_esperados
            )
            if num_cs and ("EXACTO" in met_cs or "CORREGIDO" in met_cs):
                return num_cs, crudo_cs, f"{met_cs} [CamScanner]", ang_cs
            return None

        textos = _obtener_texto_ocr(image_bytes)
        votos_tot: Counter = Counter()
        votos_no: Counter = Counter()
        for t in textos:
            _votar_texto_pdf(t, votos_tot, votos_no)

        if not textos or not votos_tot:
            respaldo = _respaldo_multi_orientacion() or _respaldo_camscanner()
            return respaldo if respaldo is not None else (None, None, "ILEGIBLE", 0)

        mejor_no = votos_no.most_common(1)[0][0] if votos_no else None
        best_no_pts = votos_no.most_common(1)[0][1] if votos_no else 0
        mejor_crudo = mejor_no or votos_tot.most_common(1)[0][0]

        if cierres_esperados:
            esperados = set(cierres_esperados)
            for num, _v in votos_no.most_common():
                if num in esperados:
                    return num, num, "EXACTO", 0
            if best_no_pts < 10:
                for num, t_pts in votos_tot.most_common():
                    if t_pts >= 2 and num in esperados:
                        return num, num, "EXACTO", 0
            respaldo = _respaldo_multi_orientacion()
            if respaldo is not None:
                return respaldo
            if best_no_pts < 15:
                for num, p_pts in votos_no.most_common():
                    if p_pts < 5 or len(num) < 4:
                        continue
                    coincidencias = [
                        esp for esp in esperados
                        if len(esp) == len(num) and _levenshtein(num, esp) == 1
                    ]
                    if len(coincidencias) == 1:
                        esp = coincidencias[0]
                        return esp, num, f"CORREGIDO ({num}➔{esp})", 0
            respaldo_cs = _respaldo_camscanner()
            if respaldo_cs is not None:
                return respaldo_cs
            return None, mejor_crudo, "SIN_COINCIDENCIA", 0

        return mejor_crudo, mejor_crudo, "LIBRE", 0
    except Exception:
        return None, None, "ERROR", 0


# ═══════════════════════════════════════════════════════════════════
#  2. CONVERSIÓN PDF -> JPG LIGERO + OCR MULTI-ORIENTACIÓN (0°/90°/180°/270°)
# ═══════════════════════════════════════════════════════════════════
NUMEROS_PLANTILLA_IGNORAR = {
    "5713000", "0517253", "517253", "5113285",
    "18022948", "18675066", "13326829", "41457130", "41205172",
}
_PATRONES_NO_PDF = (
    r"No0?\.\s*(\d{3,12})(?!\d)",
    r"N[°º]\.?\s*(\d{3,12})(?!\d)",
    r"N[o0]\s*[.:]?\s*(\d{3,12})(?!\d)",
)


def _renderizar_pagina_pdf_pil(page, dpi: int = 150, max_width: int = 1600):
    pix = page.get_pixmap(dpi=dpi)
    modo = "RGBA" if pix.alpha else "RGB"
    img = Image.frombytes(modo, (pix.width, pix.height), pix.samples).convert("RGB")
    mayor = max(img.width, img.height)
    if mayor > max_width:
        ratio = max_width / mayor
        img = img.resize(
            (max(1, int(img.width * ratio)), max(1, int(img.height * ratio))),
            Image.Resampling.LANCZOS,
        )
    return img


def _img_pil_a_jpg_bytes(img, quality: int = 78) -> bytes:
    out = io.BytesIO()
    img.convert("RGB").save(out, format="JPEG", quality=quality, optimize=True)
    return out.getvalue()


def _comprimir_pixmap_a_jpg_ligero(raw_png_bytes: bytes, max_width: int = 1600, quality: int = 78) -> bytes:
    if not _HAS_PIL:
        raise RuntimeError("Pillow (PIL) no está instalado para comprimir imágenes PDF.")
    img = Image.open(io.BytesIO(raw_png_bytes)).convert("RGB")
    mayor = max(img.width, img.height)
    if mayor > max_width:
        ratio = max_width / mayor
        img = img.resize(
            (max(1, int(img.width * ratio)), max(1, int(img.height * ratio))),
            Image.Resampling.LANCZOS,
        )
    return _img_pil_a_jpg_bytes(img, quality=quality)


def convertir_pdf_a_lista_jpg(
    pdf_path: str,
    log_fn: Callable[[str], None],
    progress_fn: Callable[[int], None],
    cancel_event: Optional[threading.Event] = None,
) -> list[tuple[int, bytes]]:
    if not _HAS_PYMUPDF:
        raise ValueError("PyMuPDF (pymupdf) no está instalado para procesar archivos PDF.")
    if not _HAS_PIL:
        raise ValueError("Pillow (PIL) no está instalado para procesar archivos PDF.")
    doc = pymupdf.open(pdf_path)
    paginas_jpg: list[tuple[int, bytes]] = []
    try:
        total_pags = len(doc)
        log_fn(f"<br><b>🖼️ [FASE PDF 1/2] Convirtiendo {total_pags} páginas del PDF a fotos .JPG ligeras...</b>")
        for i in range(total_pags):
            _check_cancel(cancel_event)
            img = _renderizar_pagina_pdf_pil(doc[i], dpi=150, max_width=1600)
            paginas_jpg.append((i, _img_pil_a_jpg_bytes(img, quality=78)))
    finally:
        doc.close()

    peso_prom_kb = (sum(len(b) for _, b in paginas_jpg) / max(1, len(paginas_jpg))) / 1024
    log_fn(f"&nbsp;&nbsp;✅ {len(paginas_jpg)} fotos .JPG generadas (Peso promedio: <b>{peso_prom_kb:.0f} KB</b> por foto).")
    progress_fn(84)
    return paginas_jpg


def _candidatos_factura_pdf(raw: str) -> list[str]:
    """Devuelve [sin_ceros, raw] en orden determinista filtrando longitudes inválidas y teléfonos plantilla."""
    sin_ceros = raw.lstrip("0") or "0"
    out: list[str] = []
    for cand in (sin_ceros, raw):
        if 3 <= len(cand) <= 12 and cand not in NUMEROS_PLANTILLA_IGNORAR and cand not in out:
            out.append(cand)
    return out


def _orden_orientaciones_pdf(img: Image.Image) -> list[int]:
    """Ordena (0, 90, 180, 270 CCW) priorizando relación de aspecto y tinta roja en el encabezado superior derecho."""
    w, h = img.size
    base = [90, 270, 0, 180] if h > w * 1.05 else [0, 180, 90, 270]
    try:
        thumb = img.convert("RGB")
        thumb.thumbnail((420, 420))
        scores: dict[int, int] = {}
        for ang in (0, 90, 180, 270):
            t_rot = thumb if ang == 0 else thumb.rotate(ang, expand=True)
            tw, th = t_rot.size
            band = t_rot.crop((int(tw * 0.45), 0, tw, int(th * 0.28)))
            r_ch, g_ch, b_ch = band.split()
            red_diff = ImageChops.subtract(r_ch, ImageChops.lighter(g_ch, b_ch))
            red_px = sum(red_diff.histogram()[40:])
            ratio = red_px / max(1, band.width * band.height)
            scores[ang] = red_px if (red_px >= 8 and ratio < 0.20) else 0
        if max(scores.values()) > 0:
            return sorted(base, key=lambda a: (-scores[a], base.index(a)))
    except Exception:
        pass
    return base


def _votar_texto_pdf(t: str, votos_tot: Counter, votos_no: Counter) -> None:
    if not t:
        return
    vistos_no: set[str] = set()
    for pat in _PATRONES_NO_PDF:
        for m in re.finditer(pat, t, re.IGNORECASE):
            raw = m.group(1)
            if raw in NUMEROS_PLANTILLA_IGNORAR:
                continue
            for cand in _candidatos_factura_pdf(raw):
                if cand not in vistos_no:
                    vistos_no.add(cand)
                    votos_tot[cand] += 5
                    votos_no[cand] += 5
    for m in re.finditer(r"(?<!\d)(\d{3,12})(?!\d)", t):
        raw = m.group(1)
        if raw in NUMEROS_PLANTILLA_IGNORAR:
            continue
        for cand in _candidatos_factura_pdf(raw):
            votos_tot[cand] += 1


def _buscar_hit_rapido_pdf(votos_no: Counter, esperados: set[str], min_pts: int = 10) -> Optional[str]:
    if not esperados or not votos_no:
        return None
    for cand, pts in votos_no.most_common():
        if pts < min_pts:
            break
        if cand in esperados:
            return cand
    return None


def _evaluar_encabezado_pdf_rapido(
    img_rot, esperados: set[str], votos_tot: Counter, votos_no: Counter,
) -> Optional[str]:
    w, h = img_rot.size
    crop = img_rot.crop((int(w * 0.45), 0, w, int(h * 0.28))).convert("RGB")
    if crop.width < 950:
        sc = 950 / max(1, crop.width)
        crop = crop.resize((950, max(1, int(crop.height * sc))), Image.Resampling.LANCZOS)

    # Canal verde: conserva tanto "No." (negro) como los dígitos rojos a máxima resolución de luminancia.
    _, g_ch, _ = crop.split()
    g_auto = ImageOps.expand(ImageOps.autocontrast(g_ch, cutoff=1), border=12, fill=255)
    g_high = ImageOps.expand(
        ImageEnhance.Contrast(ImageOps.autocontrast(g_ch, cutoff=1)).enhance(2.4),
        border=12,
        fill=255,
    )
    g_bw = g_auto.point(lambda p: 255 if p > 155 else 0, mode="1").convert("L")
    g_sharp_base = g_ch.filter(ImageFilter.SHARPEN) if _HAS_IMAGEFILTER else g_ch
    g_sharp = ImageOps.expand(g_sharp_base, border=12, fill=255)

    for v, psm in (
        (g_auto, "--psm 6"),
        (g_high, "--psm 6"),
        (g_auto, "--psm 11"),
        (g_bw, "--psm 6"),
        (g_sharp, "--psm 6"),
    ):
        try:
            t = pytesseract.image_to_string(v, config=f"{psm} {_TESSERACT_WHITELIST}", timeout=2)
            _votar_texto_pdf(t, votos_tot, votos_no)
            hit = _buscar_hit_rapido_pdf(votos_no, esperados, min_pts=10)
            if hit:
                return hit
        except Exception:
            continue
    return None


def _evaluar_encabezado_pdf_profundo(
    img_rot, esperados: set[str], votos_tot: Counter, votos_no: Counter,
) -> Optional[str]:
    w, h = img_rot.size
    crop_wide = img_rot.crop((int(w * 0.20), 0, w, int(h * 0.34))).convert("RGB")
    if crop_wide.width < 1100:
        sc = 1100 / max(1, crop_wide.width)
        crop_wide = crop_wide.resize((1100, max(1, int(crop_wide.height * sc))), Image.Resampling.LANCZOS)

    _, g_w, _ = crop_wide.split()
    gw_auto = ImageOps.autocontrast(g_w, cutoff=2)
    gw_high = ImageEnhance.Contrast(gw_auto).enhance(2.5)
    gw_inv = ImageOps.invert(gw_auto)

    for v in (gw_auto, gw_high, gw_inv):
        for psm in ("--psm 6", "--psm 11"):
            try:
                t = pytesseract.image_to_string(v, config=f"{psm} {_TESSERACT_WHITELIST}", timeout=2)
                _votar_texto_pdf(t, votos_tot, votos_no)
                hit = _buscar_hit_rapido_pdf(votos_no, esperados, min_pts=10)
                if hit:
                    return hit
            except Exception:
                continue
    return None


def leer_numero_ocr_pdf_con_angulo(
    imagen: Any, cierres_esperados: Optional[list[str]] = None,
) -> tuple[Optional[str], Optional[str], str, int]:
    if not _OCR_AVAILABLE:
        return None, None, "SIN_OCR", 0
    try:
        if isinstance(imagen, (bytes, bytearray, memoryview)):
            img = ImageOps.exif_transpose(Image.open(io.BytesIO(imagen)))
        else:
            img = ImageOps.exif_transpose(imagen)
        esperados = set(cierres_esperados) if cierres_esperados else set()
        orden = _orden_orientaciones_pdf(img)

        estados: list[tuple[int, Any, Counter, Counter]] = []
        # Fase 1: Encabezado superior derecho en orden prioritario (0°, 90°, 180°, 270°)
        # Nunca abortar prematuramente cuando existen cierres esperados: evaluar las 4 orientaciones.
        for ang in orden:
            img_rot = img if ang == 0 else img.rotate(ang, expand=True)
            v_tot: Counter = Counter()
            v_no: Counter = Counter()
            hit = _evaluar_encabezado_pdf_rapido(img_rot, esperados, v_tot, v_no)
            estados.append((ang, img_rot, v_tot, v_no))

            if hit:
                rot_txt = f" (Rotada {ang}°)" if ang != 0 else ""
                return hit, hit, f"EXACTO{rot_txt}", ang

            if not esperados and v_no:
                top_n, top_no = v_no.most_common(1)[0]
                if top_no >= 20:
                    rot_txt = f" (Rotada {ang}°)" if ang != 0 else ""
                    return top_n, top_n, f"LIBRE{rot_txt}", ang

        # Fase 2: Encabezado amplio solo si Fase 1 no resolvió con certeza
        for ang, img_rot, v_tot, v_no in estados:
            hit = _evaluar_encabezado_pdf_profundo(img_rot, esperados, v_tot, v_no)
            if hit:
                rot_txt = f" (Rotada {ang}°)" if ang != 0 else ""
                return hit, hit, f"EXACTO{rot_txt}", ang

        # Decisión global comparando todas las orientaciones evaluadas
        best_no_pts, best_no_tot, best_no_len_neg, best_no_num, best_no_ang = 0, 0, -99, None, 0
        for ang, _, v_tot, v_no in estados:
            for num, p_pts in v_no.items():
                clave = (p_pts, v_tot[num], -len(num))
                if clave > (best_no_pts, best_no_tot, best_no_len_neg):
                    best_no_pts, best_no_tot, best_no_len_neg, best_no_num, best_no_ang = (
                        p_pts, v_tot[num], -len(num), num, ang
                    )

        if esperados:
            best_ex_p, best_ex_t, best_ex_num, best_ex_ang = -1, -1, None, 0
            for ang, _, v_tot, v_no in estados:
                for num, t_pts in v_tot.items():
                    if num in esperados:
                        p_pts = v_no.get(num, 0)
                        if p_pts > 0 or (t_pts >= 2 and best_no_pts < 10):
                            if (p_pts, t_pts) > (best_ex_p, best_ex_t):
                                best_ex_p, best_ex_t, best_ex_num, best_ex_ang = p_pts, t_pts, num, ang
            if best_ex_num is not None:
                rot_txt = f" (Rotada {best_ex_ang}°)" if best_ex_ang != 0 else ""
                return best_ex_num, best_ex_num, f"EXACTO{rot_txt}", best_ex_ang

            # Rescate difuso ultra-estricto: solo si no hubo lectura unánime de otra factura,
            # proviene de encabezado No. real, misma longitud >= 4 y distancia 1 sin ambigüedad.
            if best_no_pts < 15:
                cands_corr = []
                for ang, _, v_tot, v_no in estados:
                    for num, p_pts in v_no.items():
                        if p_pts >= 5 and len(num) >= 4:
                            cands_corr.append((p_pts, v_tot[num], -len(num), num, ang))
                cands_corr.sort(reverse=True)
                for _p, _t, _nl, num, ang in cands_corr:
                    coincidencias = [
                        esp for esp in esperados
                        if len(esp) == len(num) and _levenshtein(num, esp) == 1
                    ]
                    if len(coincidencias) == 1:
                        esp = coincidencias[0]
                        rot_txt = f" (Rotada {ang}°)" if ang != 0 else ""
                        return esp, num, f"CORREGIDO ({num}➔{esp}){rot_txt}", ang

            if best_no_num is not None:
                ang_seguro = best_no_ang if best_no_pts >= 10 else 0
                return None, best_no_num, "SIN_COINCIDENCIA", ang_seguro

            best_any_pts, best_any_len_neg, best_any_num = 0, -99, None
            for _ang, _, v_tot, _ in estados:
                for n, p in v_tot.most_common(3):
                    if (p, -len(n)) > (best_any_pts, best_any_len_neg):
                        best_any_pts, best_any_len_neg, best_any_num = p, -len(n), n
            if best_any_num is not None:
                return None, best_any_num, "SIN_COINCIDENCIA", 0
            return None, None, "ILEGIBLE", 0

        if best_no_num is not None:
            rot_txt = f" (Rotada {best_no_ang}°)" if best_no_ang != 0 else ""
            return best_no_num, best_no_num, f"LIBRE{rot_txt}", best_no_ang
        return None, None, "ILEGIBLE", 0
    except Exception:
        return None, None, "ERROR", 0


def _rotar_bytes_angulo(image_bytes: bytes, angulo: int) -> bytes:
    ang = angulo % 360
    if ang == 0 or not _HAS_PIL:
        return image_bytes
    try:
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(image_bytes))).convert("RGB")
        img = img.rotate(ang, expand=True)
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=78, optimize=True)
        return out.getvalue()
    except Exception:
        return image_bytes


def _procesar_una_foto(
    file_bytes: bytes,
    media: str,
    frow: int,
    cierres_esperados: list[str],
    usar_respaldo_camscanner: bool = True,
    enderezar_camscanner: bool = True,
    intensidad_camscanner: int = ESCANEO_INTENSIDAD_DEFAULT,
) -> tuple:
    try:
        with zipfile.ZipFile(io.BytesIO(file_bytes)) as z:
            if media not in z.namelist():
                return media, frow, None, None, "NO_ENCONTRADA", 0
            data_img = z.read(media)
    except Exception:
        return media, frow, None, None, "ERROR_ZIP", 0
    if (
        usar_respaldo_camscanner
        and enderezar_camscanner
        and intensidad_camscanner == ESCANEO_INTENSIDAD_DEFAULT
    ):
        num_final, num_crudo, metodo, angulo = leer_numero_ocr_detallado_con_angulo(
            data_img, cierres_esperados=cierres_esperados
        )
    else:
        num_final, num_crudo, metodo, angulo = leer_numero_ocr_detallado_con_angulo(
            data_img,
            cierres_esperados=cierres_esperados,
            usar_respaldo_camscanner=usar_respaldo_camscanner,
            enderezar_camscanner=enderezar_camscanner,
            intensidad_camscanner=intensidad_camscanner,
        )
    return media, frow, num_final, num_crudo, metodo, angulo


def asociar_fotos_facturas_por_ocr(
    cierres, fotos, img_packer, log_fn: Callable[[str], None], progress_fn: Callable[[int], None],
    cancel_event: Optional[threading.Event] = None,
    usar_respaldo_camscanner: bool = True,
    enderezar_camscanner: bool = True,
    intensidad_camscanner: int = ESCANEO_INTENSIDAD_DEFAULT,
):
    asignadas: dict[str, tuple[str, int, int]] = {}
    huerfanas: list[tuple[str, int, Optional[str], int]] = []
    if not fotos:
        return asignadas, huerfanas

    inv_por_num = {inv: crow for crow, inv in cierres}
    cierres_esperados = list(inv_por_num.keys())
    total_fotos = len(fotos)
    ocr_hits = 0

    log_fn(
        f"<br><b>🔍 [FASE OCR] Analizando {total_fotos} fotos de comprobantes "
        f"(Esperando {len(cierres_esperados)} facturas del Excel)...</b>"
    )

    resultados: list[tuple[str, int, Optional[str], Optional[str], str, int]] = []
    completadas = 0
    extra_ocr_args = (
        ()
        if (
            usar_respaldo_camscanner
            and enderezar_camscanner
            and intensidad_camscanner == ESCANEO_INTENSIDAD_DEFAULT
        )
        else (usar_respaldo_camscanner, enderezar_camscanner, intensidad_camscanner)
    )
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        futures = [
            executor.submit(
                _procesar_una_foto,
                img_packer._file_bytes, media, frow, cierres_esperados, *extra_ocr_args,
            )
            for frow, media in fotos
        ]
        for future in concurrent.futures.as_completed(futures):
            _check_cancel(cancel_event)
            res_foto = future.result()
            resultados.append(res_foto)
            completadas += 1
            progress_fn(45 + int((completadas / total_fotos) * 35))

            _media, frow, num_final, num_crudo, metodo, _ang = res_foto
            fila_hum = frow + 1
            num_crudo_html = html.escape(str(num_crudo)) if num_crudo is not None else ""
            metodo_html = html.escape(str(metodo))
            num_final_html = html.escape(str(num_final)) if num_final is not None else ""
            if num_final and num_final in inv_por_num:
                log_fn(
                    f"&nbsp;&nbsp;📸 <b>[{completadas}/{total_fotos}]</b> Fila Excel {fila_hum} │ "
                    f"OCR detectó: <span style='color:#38bdf8;'><b>{num_crudo_html}</b></span> ({metodo_html}) ➔ "
                    f"<span style='color:#4ade80;'><b>✅ Coincide con Factura N° {num_final_html}</b></span>"
                )
            elif num_crudo:
                log_fn(
                    f"&nbsp;&nbsp;📸 <b>[{completadas}/{total_fotos}]</b> Fila Excel {fila_hum} │ "
                    f"OCR leyó: <span style='color:#facc15;'><b>'{num_crudo_html}'</b></span> ➔ "
                    f"<span style='color:#facc15;'>⚠️ No coincide con facturas del Excel → Pasa a Huérfanas</span>"
                )
            else:
                log_fn(
                    f"&nbsp;&nbsp;📸 <b>[{completadas}/{total_fotos}]</b> Fila Excel {fila_hum} │ "
                    f"<span style='color:#94a3b8;'>OCR sin número legible</span> ➔ "
                    f"<span style='color:#facc15;'>⚠️ Guardada en Galería de Huérfanas</span>"
                )

    # Orden determinista por fila/media independientemente del orden en que terminen los hilos.
    resultados.sort(key=lambda r: (r[1], r[0]))

    for media, frow, num_final, num_crudo, metodo, angulo in resultados:
        fila_hum = frow + 1
        num_final_html = html.escape(str(num_final)) if num_final is not None else ""

        if num_final and num_final in inv_por_num:
            ang_ok = angulo if ("EXACTO" in metodo or "CORREGIDO" in metodo) else 0
            if num_final not in asignadas:
                asignadas[num_final] = (media, frow, ang_ok)
                ocr_hits += 1
            else:
                fila_prev = asignadas[num_final][1] + 1
                log_fn(
                    f"&nbsp;&nbsp;<span style='color:#facc15;'>⚠️ Factura N° <b>{num_final_html}</b> duplicada: "
                    f"se conserva foto de Fila {fila_prev}; Fila {fila_hum} pasa a Huérfanas</span>"
                )
                huerfanas.append((media, frow, num_crudo, ang_ok))
        elif num_crudo:
            huerfanas.append((media, frow, num_crudo, 0))
        else:
            huerfanas.append((media, frow, None, 0))

    # Decisión 4: SOLO OCR. No se asigna ninguna foto por cercanía de fila.
    # Las que no tengan número legible o no coincidan van a huérfanas.
    facturas_sin_foto = [num for num in cierres_esperados if num not in asignadas]
    log_fn(
        f"<b>🏁 Resumen OCR Excel:</b> <span style='color:#4ade80;'>{ocr_hits} por OCR</span>, "
        f"<span style='color:#facc15;'>{len(huerfanas)} huérfanas</span>, "
        f"{len(facturas_sin_foto)} factura(s) sin foto.<br>"
    )
    return asignadas, huerfanas


# ═══════════════════════════════════════════════════════════════════
#  EMPAQUETADOR DE IMÁGENES EN MEMORIA
# ═══════════════════════════════════════════════════════════════════
def _normalizar_ruta_ooxml(target: str, base_dir: str = "xl") -> str:
    raw = (target or "").strip().replace("\\", "/")
    if not raw:
        return ""
    if raw.startswith("/"):
        return posixpath.normpath(raw.lstrip("/"))
    return posixpath.normpath(posixpath.join(base_dir, raw)).lstrip("/")


def _leer_dimensiones_hoja(
    z: zipfile.ZipFile, sheet_path: str,
) -> tuple[dict[int, float], dict[int, float], float, float]:
    """Extrae alturas de fila (pt) y anchos de columna (caracteres) desde el XML de la hoja."""
    import xml.etree.ElementTree as ET

    row_heights_pt: dict[int, float] = {}
    col_widths_ch: dict[int, float] = {}
    default_row_h_pt = 15.0
    default_col_w_ch = 8.43
    if not sheet_path or sheet_path not in z.namelist():
        return row_heights_pt, col_widths_ch, default_row_h_pt, default_col_w_ch

    try:
        root = ET.fromstring(z.read(sheet_path))
        for el in root.iter():
            tag = el.tag.split("}")[-1]
            if tag == "sheetFormatPr":
                raw_drh = el.attrib.get("defaultRowHeight")
                raw_dcw = el.attrib.get("defaultColWidth")
                if raw_drh:
                    try:
                        val = float(raw_drh)
                        if val > 0:
                            default_row_h_pt = val
                    except ValueError:
                        pass
                if raw_dcw:
                    try:
                        val = float(raw_dcw)
                        if val > 0:
                            default_col_w_ch = val
                    except ValueError:
                        pass
            elif tag == "col":
                raw_min = el.attrib.get("min")
                raw_max = el.attrib.get("max")
                raw_w = el.attrib.get("width")
                if raw_min and raw_max and raw_w:
                    try:
                        cmin = max(1, int(raw_min))
                        cmax = min(int(raw_max), 256)
                        w_val = float(raw_w)
                        if w_val > 0 and cmax >= cmin:
                            for c_idx in range(cmin - 1, cmax):
                                col_widths_ch[c_idx] = w_val
                    except ValueError:
                        pass
            elif tag == "row":
                raw_r = el.attrib.get("r")
                raw_ht = el.attrib.get("ht")
                if raw_r and raw_ht:
                    try:
                        r_idx = int(raw_r) - 1
                        ht_val = float(raw_ht)
                        if r_idx >= 0 and ht_val > 0:
                            row_heights_pt[r_idx] = ht_val
                    except ValueError:
                        pass
    except Exception:
        pass
    return row_heights_pt, col_widths_ch, default_row_h_pt, default_col_w_ch


def _resolver_celda_visual_anchor(
    anchor,
    ns: dict[str, str],
    row_heights_pt: dict[int, float],
    col_widths_ch: dict[int, float],
    default_row_h_pt: float,
    default_col_w_ch: float,
) -> Optional[tuple[int, int, float]]:
    """Resuelve (best_row, best_col, y_sort) donde recae visualmente la mayor parte de la imagen."""
    frm = anchor.find("xdr:from", ns)
    if frm is None:
        return None
    row_el = frm.find("xdr:row", ns)
    col_el = frm.find("xdr:col", ns)
    if row_el is None or col_el is None or row_el.text is None or col_el.text is None:
        return None

    def _anchor_int(parent, tag_name: str, default: int = 0) -> int:
        el = parent.find(tag_name, ns) if parent is not None else None
        if el is None or el.text is None:
            return default
        try:
            return int(float(el.text.strip()))
        except ValueError:
            return default

    try:
        from_row = int(float(row_el.text.strip()))
        from_col = int(float(col_el.text.strip()))
    except ValueError:
        return None
    if from_row < 0 or from_col < 0:
        return None

    from_row_off = max(0, _anchor_int(frm, "xdr:rowOff", 0))
    from_col_off = max(0, _anchor_int(frm, "xdr:colOff", 0))

    def _row_emu(r: int) -> float:
        return max(1.0, row_heights_pt.get(r, default_row_h_pt)) * 12700.0

    def _col_emu(c: int) -> float:
        return max(1.0, col_widths_ch.get(c, default_col_w_ch) * 7.5 + 5.0) * 9525.0

    to = anchor.find("xdr:to", ns)
    to_row_el = to.find("xdr:row", ns) if to is not None else None
    to_col_el = to.find("xdr:col", ns) if to is not None else None
    if (
        to is not None
        and to_row_el is not None and to_row_el.text is not None
        and to_col_el is not None and to_col_el.text is not None
    ):
        try:
            to_row = int(float(to_row_el.text.strip()))
            to_col = int(float(to_col_el.text.strip()))
        except ValueError:
            return from_row, from_col, float(from_row)

        to_row_off = max(0, _anchor_int(to, "xdr:rowOff", 0))
        to_col_off = max(0, _anchor_int(to, "xdr:colOff", 0))

        if to_row <= from_row or (to_row - from_row) > 500:
            best_row = from_row
        else:
            best_row, best_ov_r = from_row, -1.0
            for r in range(from_row, to_row + 1):
                rh = max(_row_emu(r), float(from_row_off) if r == from_row else 0.0)
                y0 = float(from_row_off) if r == from_row else 0.0
                y1 = float(to_row_off) if r == to_row else rh
                ov = max(0.0, min(rh, y1) - max(0.0, y0))
                if ov > best_ov_r:
                    best_ov_r, best_row = ov, r

        if to_col <= from_col or (to_col - from_col) > 100:
            best_col = from_col
        else:
            best_col, best_ov_c = from_col, -1.0
            for c in range(from_col, to_col + 1):
                cw = max(_col_emu(c), float(from_col_off) if c == from_col else 0.0)
                x0 = float(from_col_off) if c == from_col else 0.0
                x1 = float(to_col_off) if c == to_col else cw
                ov = max(0.0, min(cw, x1) - max(0.0, x0))
                if ov > best_ov_c:
                    best_ov_c, best_col = ov, c

        denom_r = max(_row_emu(from_row), float(from_row_off) + 1.0)
        y_sort = best_row + (from_row_off / denom_r if best_row == from_row else 0.0)
        return best_row, best_col, y_sort

    ext = anchor.find("xdr:ext", ns)
    if ext is not None:
        try:
            cx = max(0.0, float(ext.attrib.get("cx", "0") or 0))
            cy = max(0.0, float(ext.attrib.get("cy", "0") or 0))
        except ValueError:
            cx, cy = 0.0, 0.0

        best_row, best_ov_r = from_row, -1.0
        rem_y = cy
        for step in range(50):
            r = from_row + step
            rh = _row_emu(r)
            avail = max(0.0, rh - float(from_row_off)) if step == 0 else rh
            ov = min(rem_y, avail)
            if ov > best_ov_r:
                best_ov_r, best_row = ov, r
            rem_y -= ov
            if rem_y <= 0.0:
                break

        best_col, best_ov_c = from_col, -1.0
        rem_x = cx
        for step in range(30):
            c = from_col + step
            cw = _col_emu(c)
            avail = max(0.0, cw - float(from_col_off)) if step == 0 else cw
            ov = min(rem_x, avail)
            if ov > best_ov_c:
                best_ov_c, best_col = ov, c
            rem_x -= ov
            if rem_x <= 0.0:
                break

        denom_r = max(_row_emu(from_row), float(from_row_off) + 1.0)
        y_sort = best_row + (from_row_off / denom_r if best_row == from_row else 0.0)
        return best_row, best_col, y_sort

    return from_row, from_col, float(from_row)


class LocalImagePacker:
    def __init__(
        self,
        file_content: bytes,
        *,
        modo_escaneo: str = "original",
        enderezar_guia: bool = False,
        intensidad_escaneo: int = ESCANEO_INTENSIDAD_DEFAULT,
    ):
        self.by_cell: dict[int, dict[int, list[str]]] = {}
        self.by_dispimg_id: dict[str, str] = {}
        self._col_counts_items: dict[int, int] = {}
        self._saved_by_key: dict[tuple[str, str, str, str, str], str] = {}
        self._file_bytes = file_content
        self.archivos_zip: dict[str, bytes] = {}
        self.modo_escaneo = modo_escaneo if modo_escaneo in MODOS_ESCANEO_VALIDOS else "original"
        self.enderezar_guia = bool(enderezar_guia)
        self.intensidad_escaneo = max(15, min(90, int(intensidad_escaneo)))
        self.fotos_escaneadas = 0
        self._parse()

    def _parse(self):
        import xml.etree.ElementTree as ET
        ns = {
            "xdr": "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
            "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
        }
        try:
            with zipfile.ZipFile(io.BytesIO(self._file_bytes)) as z:
                namelist = set(z.namelist())

                # Resolver exclusivamente la primera hoja del libro (wb.worksheets[0]).
                first_sheet_path = "xl/worksheets/sheet1.xml"
                if "xl/workbook.xml" in namelist and "xl/_rels/workbook.xml.rels" in namelist:
                    wb_rels = {}
                    for rel in ET.fromstring(z.read("xl/_rels/workbook.xml.rels")):
                        r_id, target = rel.attrib.get("Id"), rel.attrib.get("Target", "")
                        if r_id and target:
                            wb_rels[r_id] = _normalizar_ruta_ooxml(target, "xl")
                    wb_root = ET.fromstring(z.read("xl/workbook.xml"))
                    for sheet_el in wb_root.iter():
                        if sheet_el.tag.endswith("sheet"):
                            rid = sheet_el.attrib.get(
                                "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
                            )
                            if rid and rid in wb_rels:
                                first_sheet_path = wb_rels[rid]
                                break

                row_heights_pt, col_widths_ch, default_row_h_pt, default_col_w_ch = _leer_dimensiones_hoja(
                    z, first_sheet_path
                )

                sheet_dir = posixpath.dirname(first_sheet_path)
                sheet_base = posixpath.basename(first_sheet_path)
                sheet_rels_path = posixpath.join(sheet_dir, "_rels", f"{sheet_base}.rels")
                drawings: list[str] = []
                if sheet_rels_path in namelist:
                    for rel in ET.fromstring(z.read(sheet_rels_path)):
                        rel_type = (rel.attrib.get("Type") or "").lower()
                        target = rel.attrib.get("Target", "")
                        if target and (rel_type.endswith("/drawing") or ("drawing" in target.lower() and target.lower().endswith(".xml"))):
                            d_path = _normalizar_ruta_ooxml(target, sheet_dir)
                            if d_path in namelist and d_path not in drawings:
                                drawings.append(d_path)
                elif "xl/workbook.xml" not in namelist:
                    if "xl/drawings/drawing1.xml" in namelist:
                        drawings.append("xl/drawings/drawing1.xml")

                celdas_tmp: dict[tuple[int, int], list[tuple[float, int, str]]] = {}
                orden_seq = 0
                for d in drawings:
                    d_dir = posixpath.dirname(d)
                    d_base = posixpath.basename(d)
                    rel_name = posixpath.join(d_dir, "_rels", f"{d_base}.rels")
                    if rel_name not in namelist:
                        continue
                    rels = {}
                    for rel in ET.fromstring(z.read(rel_name)):
                        r_id, target = rel.attrib.get("Id"), rel.attrib.get("Target", "")
                        if r_id and target:
                            rels[r_id] = _normalizar_ruta_ooxml(target, d_dir)

                    for anchor in list(ET.fromstring(z.read(d))):
                        blip = anchor.find(".//a:blip", ns)
                        if blip is None:
                            continue
                        r_id = blip.attrib.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed")
                        if not r_id or r_id not in rels:
                            continue
                        res_celda = _resolver_celda_visual_anchor(
                            anchor, ns, row_heights_pt, col_widths_ch, default_row_h_pt, default_col_w_ch
                        )
                        if res_celda is None:
                            continue
                        best_row, best_col, y_sort = res_celda
                        media_path = rels[r_id]
                        celdas_tmp.setdefault((best_row, best_col), []).append((y_sort, orden_seq, media_path))
                        orden_seq += 1

                for (best_row, best_col), entries in celdas_tmp.items():
                    entries.sort(key=lambda item: (item[0], item[1]))
                    lista_celda = self.by_cell.setdefault(best_row, {}).setdefault(best_col, [])
                    for _ys, _seq, media_path in entries:
                        if media_path not in lista_celda:
                            lista_celda.append(media_path)
                            if 0 <= best_col <= 3:
                                self._col_counts_items[best_col] = self._col_counts_items.get(best_col, 0) + 1

                if "xl/cellimages.xml" in namelist and "xl/_rels/cellimages.xml.rels" in namelist:
                    rels_ci = {}
                    for rel in ET.fromstring(z.read("xl/_rels/cellimages.xml.rels")):
                        r_id, target = rel.attrib.get("Id"), rel.attrib.get("Target", "")
                        if r_id and target:
                            rels_ci[r_id] = _normalizar_ruta_ooxml(target, "xl")
                    root_ci = ET.fromstring(z.read("xl/cellimages.xml"))
                    for pic in root_ci.iter():
                        if pic.tag.endswith("pic"):
                            c_nv_pr, blip_el = None, None
                            for sub in pic.iter():
                                if sub.tag.endswith("cNvPr") and c_nv_pr is None:
                                    c_nv_pr = sub
                                elif sub.tag.endswith("blip") and blip_el is None:
                                    blip_el = sub
                            if c_nv_pr is not None and blip_el is not None:
                                img_id = c_nv_pr.attrib.get("name", "")
                                r_id = blip_el.attrib.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed")
                                if img_id and r_id and r_id in rels_ci:
                                    self.by_dispimg_id[img_id] = rels_ci[r_id]
        except Exception:
            pass

    def indexar_dispimg(self, filas_formulas) -> None:
        """Convierte =DISPIMG("ID_...",1) en una imagen indexada por (fila, col).

        openpyxl con data_only=True devuelve None en esas celdas; por eso se
        lee una segunda vez el libro con data_only=False solo para las fórmulas.
        """
        for r, row in enumerate(filas_formulas):
            for c, val in enumerate(row):
                if val is None:
                    continue
                m = re.search(r'DISPIMG\(\s*"([^"]+)"', str(val))
                if not m:
                    continue
                media = self.by_dispimg_id.get(m.group(1))
                if not media:
                    continue
                lista_celda = self.by_cell.setdefault(r, {}).setdefault(c, [])
                if media not in lista_celda:
                    lista_celda.append(media)
                    if 0 <= c <= 3:
                        self._col_counts_items[c] = self._col_counts_items.get(c, 0) + 1

    def fotos_comprobante(self, min_col: int = 14) -> list[tuple[int, str]]:
        result = []
        for r_idx in sorted(self.by_cell):
            for c_idx in sorted(self.by_cell[r_idx]):
                if c_idx >= min_col:
                    for media in self.by_cell[r_idx][c_idx]:
                        result.append((r_idx, media))
        return result

    def buscar_en_bloque(
        self, row_idx: int, bloque_inicio: int, row_tuple: tuple = (),
        col_range=range(4), usadas: Optional[set] = None,
        *, filas_con_item: Optional[set[int]] = None,
    ) -> Optional[str]:
        if usadas is None:
            usadas = set()
        cols_ordenadas = sorted(
            col_range,
            key=lambda c: (-self._col_counts_items.get(c, 0), -c),
        )

        # 1) Prioridad absoluta: foto en la fila exacta del ítem (o fórmula DISPIMG).
        if row_idx in self.by_cell:
            for c_idx in cols_ordenadas:
                for media in self.by_cell[row_idx].get(c_idx, []):
                    if media and media not in usadas:
                        return media
        for c_idx in cols_ordenadas:
            if c_idx < len(row_tuple) and row_tuple[c_idx] is not None:
                m = re.search(r'DISPIMG\(\s*"([^"]+)"', str(row_tuple[c_idx]))
                if m:
                    media = self.by_dispimg_id.get(m.group(1))
                    if media and media not in usadas:
                        return media

        # 2) Respaldo en filas vecinas del mismo bloque sin robar fotos propias de otro ítem.
        for r_cand in (row_idx - 1, row_idx + 1, row_idx - 2):
            if r_cand < bloque_inicio or r_cand not in self.by_cell:
                continue
            es_fila_item = (filas_con_item is not None and r_cand in filas_con_item)
            if es_fila_item and r_cand > row_idx:
                total_imgs_item = sum(
                    len(self.by_cell[r_cand].get(c_idx, []))
                    for c_idx in cols_ordenadas
                )
                if total_imgs_item <= 1:
                    continue
            for c_idx in cols_ordenadas:
                for media in self.by_cell[r_cand].get(c_idx, []):
                    if media and media not in usadas:
                        return media
        return None

    def guardar(
        self, media_name: Optional[str], prefijo: str, cliente: Any, factura: Any,
        *, rotar_angulo: int = 0, es_huerfana: bool = False, escanear_factura: bool = False,
    ) -> Optional[str]:
        if not media_name:
            return None
        try:
            with zipfile.ZipFile(io.BytesIO(self._file_bytes)) as z:
                info = z.getinfo(media_name)
                if info.file_size > MAX_IMAGE_BYTES:
                    return None
                data = z.read(media_name)
        except Exception:
            return None
        ext = os.path.splitext(media_name)[1].lower() or ".jpg"
        return self.guardar_bytes(
            data, prefijo, cliente, factura, ext,
            rotar_angulo=rotar_angulo, es_huerfana=es_huerfana, escanear_factura=escanear_factura,
        )

    def guardar_bytes(
        self, data: bytes, prefijo: str, cliente: Any, factura: Any, ext: str = ".png",
        *, rotar_angulo: int = 0, es_huerfana: bool = False, escanear_factura: bool = False,
    ) -> Optional[str]:
        fue_escaneada = False
        if escanear_factura and _HAS_CV2 and (self.modo_escaneo != "original" or self.enderezar_guia):
            data_cs, _ = procesar_camscanner(
                data,
                modo=self.modo_escaneo,
                enderezar=self.enderezar_guia,
                intensidad=self.intensidad_escaneo,
                rotar_angulo=rotar_angulo,
                formato_salida=".jpg",
                calidad_jpg=88,
            )
            if data_cs:
                data = data_cs
                ext = ".jpg"
                rotar_angulo = 0
                fue_escaneada = True

        normalizada = _normalizar_bytes_imagen(data, ext, rotar_angulo=rotar_angulo)
        if normalizada is None:
            return None
        data_final, ext_final = normalizada

        prefijo_limpio = sanitize_prefix(prefijo, "IMG")
        es_huerfana_real = es_huerfana or (
            str(cliente or "").strip().casefold() == "_huerfanas"
            and prefijo_limpio.upper().startswith(_PREFIJOS_HUERFANA)
        )
        if es_huerfana_real:
            carpeta_cli = "_huerfanas"
        else:
            carpeta_cli = sanitize_folder_name(cliente, "cliente", bloquear_reservadas=True)
        carpeta_fac = sanitize_folder_name(factura, "factura", bloquear_reservadas=True)

        h = hashlib.md5(data_final).hexdigest()[:12]
        dedup_key = (
            carpeta_cli.casefold(),
            carpeta_fac.casefold(),
            prefijo_limpio.upper(),
            h,
            ext_final,
        )
        if dedup_key in self._saved_by_key:
            return self._saved_by_key[dedup_key]

        nombre_archivo = f"{prefijo_limpio}_{h}{ext_final}"
        ruta_final = f"static/images/{carpeta_cli}/{carpeta_fac}/{nombre_archivo}"
        self.archivos_zip[ruta_final] = data_final
        self._saved_by_key[dedup_key] = ruta_final
        if fue_escaneada:
            self.fotos_escaneadas += 1
        return ruta_final


def _huella_items(items: list[dict]) -> tuple:
    return tuple(sorted((it["descripcion_original"] or "", it["cantidad"], it["medida"] or "") for it in items))


def recolectar_textos_traduccion(
    todas_filas, col_desc: int, col_inv_dinamica: Optional[int], max_rows: int = MAX_ROWS,
) -> set[str]:
    """Junta descripciones + notas candidatas (en hasta max_rows filas) para UN solo lote."""
    textos: set[str] = set()
    inicio_der = max(14, col_inv_dinamica or 15)
    for r_idx, row in enumerate(todas_filas):
        if r_idx >= max_rows:
            break
        if es_fila_cabecera_tabla(row) or es_fila_resumen_contenedor(row):
            continue

        if col_desc < len(row) and row[col_desc] is not None:
            val = _normalizar_texto(row[col_desc])
            if val and _tiene_chino(val) and not detectar_serial_contenedor((val,)):
                textos.add(val)

        # Notas en col 0/1/2 (sin incluir la columna de descripción).
        for c in (0, 1, 2):
            if c == col_desc or c >= len(row) or row[c] is None:
                continue
            val = _normalizar_texto(row[c])
            if not val or not _tiene_chino(val):
                continue
            if any(k in val for k in ("柜号", "单号", "产品", "客户编号")):
                continue
            if _DATE_RE.search(val) or re.search(r"0\d{3}[-\s]?\d{7,8}", val) or detectar_serial_contenedor((val,)):
                continue
            if re.search(r"(NO|N[°º])", val.upper()) and not es_texto_nota_operativa(val):
                continue
            if es_texto_nota_operativa(val) or _NOTA_DESC_RE.search(val) or (
                c in (0, 1) and (re.search(r"[,，。;；!！?？:\s]", val) or len(val) >= 5)
            ):
                textos.add(val)

        # Notas a la derecha de la factura (incluyendo columnas contiguas, excluyendo col_inv_dinamica).
        for c in range(inicio_der, len(row)):
            if c == col_inv_dinamica or row[c] is None:
                continue
            val_raw = row[c]
            if isinstance(val_raw, (int, float)):
                continue
            val = _normalizar_texto(val_raw)
            if not val or not _tiene_chino(val):
                continue
            if val in ("已送",) or limpiar_numero_factura(val):
                continue
            if re.match(r"^\d+(?:[.,]\d+)?\s*立方$", val) or re.match(r"^\d+(?:[.,]\d+)?$", val):
                continue
            if _DATE_RE.search(val) or re.search(r"0\d{3}[-\s]?\d{7,8}", val) or detectar_serial_contenedor((val,)):
                continue
            textos.add(val)
    return textos


# ═══════════════════════════════════════════════════════════════════
#  MOTOR DE PRE-PROCESAMIENTO CON REPORTE EN TIEMPO REAL
# ═══════════════════════════════════════════════════════════════════
def ejecutar_preprocesamiento(
    excel_path: str, contenedor_manual: str, procesar_fotos_comprobantes: bool,
    pdf_path: Optional[str], output_zip_path: str,
    log_fn: Callable[[str], None], progress_fn: Callable[[int], None],
    deepseek_api_key: Optional[str] = None,
    cancel_event: Optional[threading.Event] = None,
    modo_escaneo: str = ESCANEO_MODO_DEFAULT,
    enderezar_guia: bool = True,
    intensidad_escaneo: int = ESCANEO_INTENSIDAD_DEFAULT,
) -> dict:
    _check_cancel(cancel_event)
    modo_escaneo_eff = modo_escaneo if modo_escaneo in MODOS_ESCANEO_VALIDOS else ESCANEO_MODO_DEFAULT
    intensidad_eff = max(15, min(90, int(intensidad_escaneo)))

    with open(excel_path, "rb") as f:
        file_content = f.read()

    validate_file(file_content, excel_path)
    file_hash = content_hash(file_content)
    contenedor_num = contenedor_manual.strip().upper()

    log_fn(f"📦 <b>Abriendo Excel:</b> {html.escape(os.path.basename(excel_path))} <span style='color:#94a3b8;'>(Hash: {file_hash[:12]})</span>")
    if modo_escaneo_eff != "original" or enderezar_guia:
        if _HAS_CV2:
            etq_modo = (
                "CamScanner Color (Realce Mágico)"
                if modo_escaneo_eff == "color"
                else ("CamScanner Alto Contraste (B/N)" if modo_escaneo_eff == "bw" else "Original (Solo enderezado)")
            )
            log_fn(
                f"✨ <b>Escáner de facturas Excel (CamScanner):</b> {html.escape(etq_modo)} │ "
                f"Enderezar: {'Sí' if enderezar_guia else 'No'} │ Contraste: {intensidad_eff}%"
            )
        else:
            log_fn(
                "<span style='color:#facc15;'>⚠️ OpenCV (cv2) no detectado: las fotos de facturas del Excel "
                "se empaquetarán sin filtro CamScanner.</span>"
            )
    progress_fn(5)

    try:
        wb = openpyxl.load_workbook(io.BytesIO(file_content), read_only=True, data_only=True)
    except Exception as e:
        raise ValueError(f"No se pudo abrir el Excel: {e}")

    try:
        # Decisión 3: SIEMPRE la primera hoja del libro (no wb.active).
        ws = wb.worksheets[0]
        img_packer = LocalImagePacker(
            file_content,
            modo_escaneo=modo_escaneo_eff,
            enderezar_guia=enderezar_guia,
            intensidad_escaneo=intensidad_eff,
        )
        todas_filas = list(ws.iter_rows(values_only=True))
    finally:
        wb.close()

    # Decisión 6: openpyxl con data_only=True devuelve None en =DISPIMG(...).
    # Se lee una segunda vez con data_only=False solo para indexar esas fórmulas.
    wb_formulas = None
    try:
        wb_formulas = openpyxl.load_workbook(io.BytesIO(file_content), read_only=True, data_only=False)
        ws_formulas = wb_formulas.worksheets[0]
        img_packer.indexar_dispimg(list(ws_formulas.iter_rows(values_only=True)))
    except Exception as e:
        log_fn(f"<span style='color:#facc15;'>⚠️ No se pudieron indexar fórmulas DISPIMG: {html.escape(str(e))}</span>")
    finally:
        if wb_formulas is not None:
            try:
                wb_formulas.close()
            except Exception:
                pass

    total_img_indexadas = sum(sum(len(m) for m in cols.values()) for cols in img_packer.by_cell.values())
    log_fn(f"📑 Lectura completada: <b>{len(todas_filas)} filas</b> y <b>{total_img_indexadas} imágenes</b> incrustadas detectadas.")
    progress_fn(10)
    _check_cancel(cancel_event)

    errores, warnings = [], []
    if len(todas_filas) > MAX_ROWS:
        msg_trunc = (
            f"El archivo Excel tiene {len(todas_filas)} filas y supera el límite de {MAX_ROWS}; "
            f"se procesarán únicamente las primeras {MAX_ROWS} filas."
        )
        warnings.append({"fila": MAX_ROWS + 1, "mensaje": msg_trunc})
        log_fn(f"<span style='color:#facc15;'>⚠️ {html.escape(msg_trunc)}</span>")

    col_desc, col_qty = 5, 6
    col_desc_dinamica = col_qty_dinamica = col_peso_unit_dinamica = col_peso_total_dinamica = col_cbm_dinamica = col_inv_dinamica = None
    col_inv_header = None

    for row in todas_filas[:30]:
        row_strs = [str(c).upper().replace(" ", "") if c is not None else "" for c in row]
        if col_desc_dinamica is None:
            for c_idx, val in enumerate(row_strs):
                if any(kw in val for kw in ("品名", "产品品名", "产品名称", "DESCRIPTION", "名称")):
                    col_desc_dinamica = c_idx
                    break
        if col_qty_dinamica is None:
            for c_idx, val in enumerate(row_strs):
                if any(kw in val for kw in ("件数", "箱数", "CTNS", "CARTONS")) and "QTY/CTN" not in val:
                    col_qty_dinamica = c_idx
                    break
            if col_qty_dinamica is None:
                for c_idx, val in enumerate(row_strs):
                    if "装箱" in val or "QTY/CTN" in val:
                        continue
                    if any(kw in val for kw in ("数量QTY", "QTY", "QUANTITY")) or val == "数量":
                        col_qty_dinamica = c_idx
                        break
        if col_peso_unit_dinamica is None:
            for c_idx, val in enumerate(row_strs):
                if any(kw in val for kw in ("单件重量", "单重", "UNITWEIGHT", "G.W/CTN")):
                    col_peso_unit_dinamica = c_idx
                    break
        if col_peso_total_dinamica is None:
            for c_idx, val in enumerate(row_strs):
                if any(kw in val for kw in ("总重量", "总重", "毛重", "TOTALWEIGHT", "TOTALG.W")):
                    col_peso_total_dinamica = c_idx
                    break
        if col_cbm_dinamica is None:
            for c_idx, val in enumerate(row_strs):
                if any(kw in val for kw in ("总立方", "总体积", "TOTALCBM")):
                    col_cbm_dinamica = c_idx
                    break
        if col_inv_header is None:
            for c_idx, val in enumerate(row_strs):
                if c_idx >= 10 and any(kw in val for kw in ("单号", "票号", "INVOICE", "FACTURA")):
                    col_inv_header = c_idx
                    break

    col_inv_dinamica, permitir_numerico_inv = elegir_col_inv(todas_filas)
    if col_inv_header is not None and (col_inv_dinamica is None or permitir_numerico_inv):
        col_inv_dinamica = col_inv_header
        permitir_numerico_inv = True

    if col_desc_dinamica is None or col_qty_dinamica is None:
        conteo_chinos, conteo_numeros, conteo_cierres_qty = {}, {}, {}
        for row in todas_filas[:250]:
            inv_test, _ = detectar_inv_no(row, col_inv_dinamica, permitir_numerico_inv)
            for c_idx, val in enumerate(row):
                if val is None:
                    continue
                val_str = str(val).strip()
                if any("\u4e00" <= ch <= "\u9fff" for ch in val_str):
                    if re.search(r"\d{2,4}[./-]\d{1,2}[./-]\d{1,2}日?", val_str):
                        continue
                    if not es_texto_nota_operativa(val_str) and not any(kw in val_str for kw in ("柜号", "单号", "NO:")) and c_idx >= 2:
                        conteo_chinos[c_idx] = conteo_chinos.get(c_idx, 0) + 1
                if parse_int_qty(val) is not None:
                    conteo_numeros[c_idx] = conteo_numeros.get(c_idx, 0) + 1
                    if inv_test and 3 <= c_idx <= 9:
                        conteo_cierres_qty[c_idx] = conteo_cierres_qty.get(c_idx, 0) + 1

        if col_desc_dinamica is None and conteo_chinos:
            col_desc_dinamica = max(conteo_chinos, key=conteo_chinos.get)
        if col_qty_dinamica is None:
            cand_cierre = {c: v for c, v in conteo_cierres_qty.items() if (col_desc_dinamica is None or c > col_desc_dinamica)}
            if cand_cierre:
                col_qty_dinamica = max(cand_cierre, key=cand_cierre.get)
            elif conteo_numeros:
                cand = {c: v for c, v in conteo_numeros.items() if (col_desc_dinamica is None or c > col_desc_dinamica)}
                col_qty_dinamica = max(cand, key=cand.get) if cand else max(conteo_numeros, key=conteo_numeros.get)

    if col_desc_dinamica is not None:
        col_desc = col_desc_dinamica
    if col_qty_dinamica is not None:
        col_qty = col_qty_dinamica
    if col_cbm_dinamica is None:
        col_cbm_dinamica = elegir_col_cbm(todas_filas, col_inv_dinamica)

    log_fn(
        f"🧭 <b>Estructura detectada:</b> Desc=Col {col_desc} │ "
        f"Cajas=Col {col_qty} │ Peso(U/T)=({col_peso_unit_dinamica}/{col_peso_total_dinamica}) │ "
        f"CBM=Col {col_cbm_dinamica} │ Factura=Col {col_inv_dinamica}"
    )

    cierres_globales = []
    for r_idx, row in enumerate(todas_filas):
        if r_idx >= MAX_ROWS:
            break
        if es_fila_cabecera_tabla(row) or es_fila_resumen_contenedor(row):
            continue
        inv, _ = detectar_inv_no(row, col_inv_dinamica, permitir_numerico_inv)
        if inv:
            cierres_globales.append((r_idx, inv))

    progress_fn(15)
    _check_cancel(cancel_event)
    textos_unicos_a_traducir = recolectar_textos_traduccion(
        todas_filas, col_desc, col_inv_dinamica, max_rows=MAX_ROWS
    )
    translator = Translator(api_key=deepseek_api_key, log_fn=log_fn)
    total_trad = len(textos_unicos_a_traducir)

    if total_trad > 0:
        log_fn(
            f"<br><b>🌐 [FASE TRADUCCIÓN] {total_trad} cadenas únicas "
            f"(descripciones + notas) en lote(s) acotados...</b>"
        )
        traducciones = translator.translate_batch(sorted(textos_unicos_a_traducir), cancel_event=cancel_event)
        diccionario_traducciones = {t: datos[0] for t, datos in traducciones.items()}

        # Log compacto: todos si son pocas; si son muchas, solo fallos.
        for t, (t_trad, fuente, err_msg) in traducciones.items():
            if total_trad <= 40 or fuente.startswith("Sin traducir") or err_msg:
                color_fuente = "#4ade80" if "Diccionario" in fuente else (
                    "#38bdf8" if "DeepSeek" in fuente else (
                        "#a78bfa" if "Caché" in fuente else "#facc15"
                    )
                )
                linea_log = (
                    f"&nbsp;&nbsp;🈯 {html.escape(t)} ➔ "
                    f"<span style='color:{color_fuente};'><b>{html.escape(t_trad)}</b></span> "
                    f"<span style='color:#94a3b8; font-size:11px;'>({html.escape(fuente)})</span>"
                )
                if err_msg:
                    linea_log += (
                        f"<br>&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;"
                        f"<span style='color:#f87171; font-size:11px;'>⚠️ {html.escape(str(err_msg))}</span>"
                    )
                log_fn(linea_log)
        progress_fn(45)
    else:
        diccionario_traducciones = {}
        log_fn("<br>ℹ️ No hay textos chinos para traducir.")
        progress_fn(45)

    _check_cancel(cancel_event)
    min_col_fotos = max(10, col_inv_dinamica - 2) if col_inv_dinamica else 14
    foto_por_factura: dict[str, tuple[str, int]] = {}
    fotos_huerfanas = []
    if procesar_fotos_comprobantes:
        fotos_comprobante = img_packer.fotos_comprobante(min_col=min_col_fotos)
        foto_por_factura_ocr, fotos_huerfanas = asociar_fotos_facturas_por_ocr(
            cierres_globales, fotos_comprobante, img_packer, log_fn, progress_fn,
            cancel_event=cancel_event,
            enderezar_camscanner=enderezar_guia,
            intensidad_camscanner=intensidad_eff,
        )
        foto_por_factura = {inv: (m, ang) for inv, (m, _row, ang) in foto_por_factura_ocr.items()}
    else:
        log_fn("<br>ℹ️ <b>OCR de fotos del Excel en espera</b> (Se priorizará el PDF y se buscará en el Excel solo si alguna factura queda sin foto).")

    progress_fn(80)
    _check_cancel(cancel_event)
    log_fn("<b>📦 [FASE CONSOLIDACIÓN] Armando facturas, clientes, pesos, notas y empaquetando fotos...</b>")

    serial_contenedor = None
    cliente_codigo, cliente_nombre = "DESCONOCIDO", "Cliente Desconocido"
    cliente_telefonos = set()
    current_items, notas_bloque = [], []
    bloque_inicio = 0
    ultima_fila_item = 0
    fotos_usadas_bloque = set()
    medias_items_usadas: set[str] = set()
    cliente_fijado_en_bloque = False

    filas_leidas = duplicados_saltados = 0
    facturas_map: dict[tuple[str, str], dict] = {}
    rangos_filas_por_factura: dict[tuple[str, str], list[tuple[int, int]]] = {}
    foto_asignada_por_numero: dict[str, tuple[str, str]] = {}

    def _consolidar_bloque(
        row_idx_fin: int, inv_no_b: str, qty_b: Optional[int],
        desc_es_item_b: bool, desc_ref_b: bool, cierre_en_item_b: bool,
        monto_b: float, cbm_b: float,
    ) -> None:
        nonlocal duplicados_saltados
        clave_fac = (cliente_codigo or "DESCONOCIDO", inv_no_b)
        cantidad_declarada = qty_b if ((not desc_es_item_b or desc_ref_b) and qty_b is not None) else None
        fila_hum = row_idx_fin + 1

        rangos_filas_por_factura.setdefault(clave_fac, []).append((bloque_inicio, row_idx_fin))

        foto_info = foto_por_factura.get(inv_no_b)
        media_foto_inv, ang_foto_inv = foto_info if foto_info else (None, 0)
        clave_foto_previa = foto_asignada_por_numero.get(inv_no_b)
        if media_foto_inv and clave_foto_previa not in (None, clave_fac):
            media_foto_inv = None
            ang_foto_inv = 0
            warnings.append({
                "fila": fila_hum,
                "mensaje": (
                    f"Factura {inv_no_b} del cliente {cliente_codigo}: la foto del número "
                    f"ya estaba asignada a otro cliente; se deja sin foto."
                ),
            })
        ruta_foto_inv = img_packer.guardar(
            media_foto_inv, f"INV_{inv_no_b}", cliente_codigo, inv_no_b,
            rotar_angulo=ang_foto_inv, escanear_factura=True,
        )
        if ruta_foto_inv:
            foto_asignada_por_numero[inv_no_b] = clave_fac

        total_cant = sum(it["cantidad"] for it in current_items)
        cantidad_efectiva = cantidad_declarada if cantidad_declarada is not None else total_cant

        notas_traducidas = []
        for n_raw in notas_bloque:
            n_es = traducir_nota_logistica(n_raw, translator)
            if n_es and n_es not in notas_traducidas:
                notas_traducidas.append(n_es)
        nota_final_str = " | ".join(notas_traducidas) if notas_traducidas else None

        if not current_items:
            msg_warn = f"Factura {inv_no_b} detectada SIN ítems previos en su bloque. Se creó vacía."
            warnings.append({"fila": fila_hum, "mensaje": msg_warn})
            log_fn(f"&nbsp;&nbsp;<span style='color:#facc15;'>⚠️ Fila {fila_hum}: {html.escape(msg_warn)}</span>")

        items_preparados = []
        for it in current_items:
            if it["foto_media"]:
                medias_items_usadas.add(it["foto_media"])
            ruta_it = img_packer.guardar(it["foto_media"], f"ITEM_{inv_no_b}", cliente_codigo, inv_no_b)
            items_preparados.append({
                "descripcion_original": it["descripcion_original"],
                "descripcion_traducida": it["descripcion_traducida"],
                "cantidad": it["cantidad"], "medida": it["medida"],
                "cbm": round(it["cbm"], 4),
                "peso_unitario": round(it.get("peso_unitario", 0.0), 2),
                "peso_total": round(it.get("peso_total", 0.0), 2),
                "foto_articulo_url": ruta_it,
            })

        peso_bloque_kg = round(sum(it["peso_total"] for it in items_preparados), 2)
        inv_html = html.escape(str(inv_no_b))

        if clave_fac in facturas_map:
            fac_ex = facturas_map[clave_fac]
            if current_items and _huella_items(items_preparados) == _huella_items(fac_ex["items"]):
                duplicados_saltados += 1
                log_fn(f"&nbsp;&nbsp;<span style='color:#94a3b8;'>⏭️ Bloque duplicado omitido para Factura N° {inv_html}</span>")
            else:
                fac_ex["cantidad_esperada"] += cantidad_efectiva
                fac_ex["cantidad_items"] += total_cant
                if cantidad_declarada is not None:
                    fac_ex["cantidad_declarada"] = (fac_ex.get("cantidad_declarada") or 0) + cantidad_declarada
                fac_ex["cantidad_discrepante"] = (
                    fac_ex.get("cantidad_declarada") is not None
                    and fac_ex["cantidad_declarada"] != fac_ex["cantidad_items"]
                )
                fac_ex["monto_mercancia"] = round(fac_ex["monto_mercancia"] + monto_b, 2)
                fac_ex["cbm_total"] = round(fac_ex["cbm_total"] + cbm_b, 4)
                if not fac_ex["foto_factura_url"] and ruta_foto_inv:
                    fac_ex["foto_factura_url"] = ruta_foto_inv
                if nota_final_str:
                    if fac_ex.get("notas_faltante") and nota_final_str not in fac_ex["notas_faltante"]:
                        fac_ex["notas_faltante"] = f"{fac_ex['notas_faltante']} | {nota_final_str}"
                    elif not fac_ex.get("notas_faltante"):
                        fac_ex["notas_faltante"] = nota_final_str
                fac_ex["items"].extend(items_preparados)
                log_fn(f"&nbsp;&nbsp;➕ Factura N° <b>{inv_html}</b> (Bloque adicional sumado: +{total_cant} cajas)")
        else:
            facturas_map[clave_fac] = {
                "numero_factura": inv_no_b,
                "cliente": {
                    "codigo": cliente_codigo, "nombre": cliente_nombre,
                    "telefono": " / ".join(sorted(cliente_telefonos)) or None,
                },
                "monto_mercancia": round(monto_b, 2),
                "cbm_total": round(cbm_b, 4),
                "cantidad_esperada": cantidad_efectiva,
                "cantidad_items": total_cant,
                "cantidad_declarada": cantidad_declarada,
                "cantidad_discrepante": (
                    cantidad_declarada is not None and cantidad_declarada != total_cant
                ),
                "foto_factura_url": ruta_foto_inv,
                "notas_faltante": nota_final_str,
                "items": items_preparados,
            }
            if cantidad_declarada is not None and cantidad_declarada != total_cant:
                warnings.append({
                    "fila": fila_hum,
                    "mensaje": (
                        f"Factura {inv_no_b}: cantidad declarada {cantidad_declarada} "
                        f"≠ ítems extraídos {total_cant}."
                    ),
                })
            icono_foto = "🖼️ Con Foto" if ruta_foto_inv else "📄 Sin Foto"
            log_peso = f" │ ⚖️ {peso_bloque_kg} kg" if peso_bloque_kg > 0 else ""
            log_nota = f" │ <span style='color:#facc15;'>📝 Nota: {html.escape(nota_final_str)}</span>" if nota_final_str else ""
            log_fn(
                f"&nbsp;&nbsp;🧾 <b>Factura N° {inv_html}</b> │ Cliente: <b>{html.escape(cliente_nombre)} ({html.escape(cliente_codigo)})</b> │ "
                f"{total_cant} cajas ({len(items_preparados)} ítems){log_peso} │ {icono_foto}{log_nota}"
            )

    filas_con_item: set[int] = set()
    for r_i, rw in enumerate(todas_filas):
        if r_i >= MAX_ROWS:
            break
        if es_fila_cabecera_tabla(rw) or es_fila_resumen_contenedor(rw):
            continue
        q_i = parse_int_qty(rw[col_qty]) if len(rw) > col_qty else None
        if not q_i:
            continue
        d_raw = str(rw[col_desc]).strip() if len(rw) > col_desc and rw[col_desc] is not None else None
        d_orig = " ".join(d_raw.replace("\n", " ").split()).strip() if d_raw else None
        if d_orig and d_orig.lower() == "nan":
            d_orig = None
        d_es_item = bool(d_orig) and not es_descripcion_no_item(d_orig, rw)
        med_i, _ = detectar_medida_con_col(rw)
        inv_i, _ = detectar_inv_no(rw, col_inv_dinamica, permitir_numerico_inv)
        d_ref = bool(inv_i is not None and not med_i and d_orig and _parece_referencia(d_orig))
        if (d_es_item or (med_i and not d_orig)) and not d_ref and not es_fila_trampa(d_orig or ""):
            filas_con_item.add(r_i)

    for row_idx, row in enumerate(todas_filas):
        if row_idx >= MAX_ROWS:
            break
        if row_idx % 200 == 0:
            _check_cancel(cancel_event)
        filas_leidas += 1
        es_cierre_candidato = False

        try:
            serial_cand = detectar_serial_contenedor(row)
            if serial_cand and not serial_contenedor:
                serial_contenedor = serial_cand
                log_fn(f"🚢 Serial de Contenedor (China) detectado: <span style='color:#38bdf8;'><b>{html.escape(serial_contenedor)}</b></span>")

            if es_fila_cabecera_tabla(row) or es_fila_resumen_contenedor(row):
                continue

            val_0 = str(row[0]).strip() if len(row) > 0 and row[0] is not None else ""
            val_1 = str(row[1]).strip() if len(row) > 1 and row[1] is not None else ""

            desc_raw = str(row[col_desc]).strip() if len(row) > col_desc and row[col_desc] is not None else None
            desc_original = " ".join(desc_raw.replace("\n", " ").split()).strip() if desc_raw else None
            if desc_original and desc_original.lower() == "nan":
                desc_original = None
            desc_es_item = bool(desc_original) and not es_descripcion_no_item(desc_original, row)

            qty = parse_int_qty(row[col_qty]) if len(row) > col_qty else None
            medida, col_medida_idx = detectar_medida_con_col(row)
            inv_no, inv_col = detectar_inv_no(row, col_inv_dinamica, permitir_numerico_inv)
            desc_referencia_en_cierre = bool(
                inv_no is not None and not medida and desc_original
                and _parece_referencia(desc_original)
            )

            es_cierre_candidato = inv_no is not None or (not desc_original and not medida and qty is not None and bool(current_items))
            en_medio_de_bloque = (len(current_items) > 0) or cliente_fijado_en_bloque or es_cierre_candidato

            codigo_cand = nombre_cand = None
            v1u = val_1.upper()

            if re.search(r"(NO|N[°º])", v1u) and not es_texto_nota_operativa(val_1):
                codigo_limpio = re.sub(r".*(NO|N[°º])[\.\:\s：．]*", "", v1u).strip()
                if codigo_limpio:
                    codigo_cand = codigo_limpio
                    nombre_cand = val_0 if (val_0 and "柜号" not in val_0 and val_0.lower() != "nan" and not es_texto_nota_operativa(val_0)) else f"Cliente {codigo_limpio}"
                else:
                    codigo_cand = val_0 if (val_0 and val_0.lower() != "nan" and not es_texto_nota_operativa(val_0)) else "DESCONOCIDO"
                    nombre_cand = codigo_cand
                if not es_cierre_candidato:
                    cliente_fijado_en_bloque = True

            if not codigo_cand and not en_medio_de_bloque:
                if (
                    val_0 and len(val_0) < 35 and not any(ch.isdigit() for ch in val_0)
                    and not es_texto_nota_operativa(val_0)
                    and not any(kw in val_0 for kw in ("共", "柜号", "单号", "产品", "图片"))
                    and val_0.lower() != "nan"
                ):
                    codigo_cand = nombre_cand = val_0
                    cliente_fijado_en_bloque = True
                elif (
                    not val_0 and val_1 and len(val_1) < 35 and not any(ch.isdigit() for ch in val_1)
                    and not es_texto_nota_operativa(val_1)
                    and not any(kw in val_1 for kw in ("客户", "编号", "共", "柜号", "单号"))
                    and val_1.lower() != "nan"
                ):
                    codigo_cand = nombre_cand = val_1
                    cliente_fijado_en_bloque = True

            if codigo_cand and codigo_cand != cliente_codigo:
                cliente_telefonos.clear()
                cliente_codigo, cliente_nombre = codigo_cand, nombre_cand

            for c_idx in range(min(5, len(row))):
                if row[c_idx] is not None:
                    for tel in re.findall(r"0\d{3}[-\s]?\d{7,8}", str(row[c_idx])):
                        cliente_telefonos.add(tel)

            for n_raw in extraer_notas_de_fila(
                row, es_cierre_candidato, en_medio_de_bloque, cliente_nombre, cliente_codigo, col_desc, col_inv_dinamica, inv_col
            ):
                if n_raw not in notas_bloque:
                    notas_bloque.append(n_raw)

            es_cierre_fantasma = es_cierre_en_fila_item = False

            if inv_no is not None and qty and (desc_es_item or (medida and not desc_original)) \
                    and not desc_referencia_en_cierre and not es_fila_trampa(desc_original or ""):
                if medida or desc_es_item:
                    foto_media = img_packer.buscar_en_bloque(
                        row_idx, bloque_inicio, row, range(4), fotos_usadas_bloque,
                        filas_con_item=filas_con_item,
                    )
                    if foto_media:
                        fotos_usadas_bloque.add(foto_media)
                    texto_guardar = desc_original or "Sin descripción"
                    peso_u, peso_t = detectar_pesos_item(row, qty, col_peso_unit_dinamica, col_peso_total_dinamica, col_medida_idx, col_qty)
                    current_items.append({
                        "descripcion_original": texto_guardar,
                        "descripcion_traducida": diccionario_traducciones.get(texto_guardar, texto_guardar),
                        "cantidad": qty, "medida": medida,
                        "cbm": detectar_cbm(row, col_cbm_dinamica),
                        "peso_unitario": peso_u, "peso_total": peso_t, "foto_media": foto_media,
                    })
                    ultima_fila_item = row_idx
                    es_cierre_en_fila_item = True

            # Referencia/destino ASCII en fila de cierre: no es ítem, es nota.
            if desc_referencia_en_cierre and desc_original \
                    and not re.search(r"0\d{3}[-\s]?\d{7,8}", desc_original) \
                    and desc_original not in notas_bloque:
                notas_bloque.append(desc_original)

            if inv_no is None:
                if qty and (desc_es_item or (medida and not desc_original)
                            or (not desc_original and not medida and bool(current_items))) \
                        and not es_fila_trampa(desc_original or ""):
                    texto_orig = (desc_original or "").strip()
                    if not texto_orig and not medida and current_items:
                        inv_no = f"S/N-{uuid4().hex[:5].upper()}"
                        inv_col = col_inv_dinamica or 16
                        es_cierre_fantasma = True
                    elif medida or desc_es_item:
                        foto_media = img_packer.buscar_en_bloque(
                            row_idx, bloque_inicio, row, range(4), fotos_usadas_bloque,
                            filas_con_item=filas_con_item,
                        )
                        if foto_media:
                            fotos_usadas_bloque.add(foto_media)
                        texto_guardar = desc_original or "Sin descripción"
                        peso_u, peso_t = detectar_pesos_item(row, qty, col_peso_unit_dinamica, col_peso_total_dinamica, col_medida_idx, col_qty)
                        current_items.append({
                            "descripcion_original": texto_guardar,
                            "descripcion_traducida": diccionario_traducciones.get(texto_guardar, texto_guardar),
                            "cantidad": qty, "medida": medida,
                            "cbm": detectar_cbm(row, col_cbm_dinamica),
                            "peso_unitario": peso_u, "peso_total": peso_t, "foto_media": foto_media,
                        })
                        ultima_fila_item = row_idx
                if not es_cierre_fantasma:
                    continue

            monto_bloque = parse_float(row[inv_col - 1]) if inv_col and inv_col > 0 and (inv_col - 1) < len(row) else 0.0
            cbm_row = detectar_cbm(row, col_cbm_dinamica)
            if es_cierre_en_fila_item and len(current_items) > 1:
                cbm_row = round(sum(it["cbm"] for it in current_items), 4)

            _consolidar_bloque(
                row_idx, inv_no, qty, desc_es_item, desc_referencia_en_cierre,
                es_cierre_en_fila_item, monto_bloque, cbm_row,
            )

            current_items, notas_bloque = [], []
            bloque_inicio = row_idx + 1
            ultima_fila_item = bloque_inicio
            fotos_usadas_bloque = set()
            cliente_fijado_en_bloque = False

        except Exception as e:
            fila_hum = row_idx + 1
            errores.append({"fila": fila_hum, "mensaje": f"{type(e).__name__}: {e}"})
            log_fn(f"&nbsp;&nbsp;<span style='color:#f87171;'>❌ Error en fila {fila_hum}: {html.escape(str(e))}</span>")
            if es_cierre_candidato:
                current_items, notas_bloque = [], []
                bloque_inicio = row_idx + 1
                ultima_fila_item = bloque_inicio
                fotos_usadas_bloque = set()
                cliente_fijado_en_bloque = False

    # Cerrar bloque final si quedaron ítems acumulados sin fila de cierre.
    if current_items:
        inv_final_auto = f"S/N-{uuid4().hex[:5].upper()}"
        fila_fin_hum = ultima_fila_item + 1
        msg_auto = f"Bloque final sin fila de cierre desde fila {bloque_inicio + 1}; cerrado automáticamente como {inv_final_auto}."
        warnings.append({"fila": fila_fin_hum, "mensaje": msg_auto})
        log_fn(f"&nbsp;&nbsp;<span style='color:#facc15;'>⚠️ Fila {fila_fin_hum}: {html.escape(msg_auto)}</span>")
        cbm_auto = round(sum(it["cbm"] for it in current_items), 4)
        _consolidar_bloque(
            ultima_fila_item, inv_final_auto, None, False, False, False, 0.0, cbm_auto,
        )

    huerfanas_lista = []
    for media, frow, num_ocr, ang_h in fotos_huerfanas:
        ruta = img_packer.guardar(
            media, f"HUERFANA_{frow + 1}", "_huerfanas", contenedor_num,
            rotar_angulo=ang_h, es_huerfana=True, escanear_factura=True,
        )
        if ruta:
            huerfanas_lista.append({"ruta_foto": ruta, "numero_ocr": num_ocr, "fila_excel": frow + 1})

    # ─────────────────────────────────────────────────────────
    #  PASADA 3: PDF en streaming por lotes -> OCR Multi-Orientación + Rescate ESTRICTO
    # ─────────────────────────────────────────────────────────
    if pdf_path and os.path.exists(pdf_path):
        if not _HAS_PYMUPDF:
            raise ValueError("PyMuPDF (pymupdf) no está instalado para procesar archivos PDF.")
        if not _HAS_PIL:
            raise ValueError("Pillow (PIL) no está instalado para procesar archivos PDF.")

        facturas_por_numero: dict[str, list[dict]] = {}
        for _clave, _fdata in facturas_map.items():
            facturas_por_numero.setdefault(_fdata["numero_factura"], []).append(_fdata)
        cierres_esperados = list(facturas_por_numero.keys())

        try:
            doc = pymupdf.open(pdf_path)
            total_jpg_bytes = 0
            pdf_asignadas = 0
            pdf_huerfanas = 0
            total_pags = 0
            try:
                total_pags = len(doc)
                log_fn(f"<br><b>🖼️ [FASE PDF 1/2] Procesando {total_pags} página(s) del PDF en lotes (.JPG ligeros + OCR en vivo)...</b>")
                batch_size = 8
                completadas_pdf = 0

                def _worker_ocr_pdf_pil(i: int, img_pil):
                    num_final, num_crudo, metodo, angulo = leer_numero_ocr_pdf_con_angulo(
                        img_pil, cierres_esperados=cierres_esperados
                    )
                    ang_norm = angulo % 360
                    if ang_norm != 0:
                        img_pil = img_pil.rotate(ang_norm, expand=True)
                    jpg_bytes = _img_pil_a_jpg_bytes(img_pil, quality=78)
                    return i, jpg_bytes, num_final, num_crudo, metodo

                for inicio_lote in range(0, total_pags, batch_size):
                    _check_cancel(cancel_event)
                    fin_lote = min(total_pags, inicio_lote + batch_size)
                    lote_imgs = [
                        (idx, _renderizar_pagina_pdf_pil(doc[idx], dpi=150, max_width=1600))
                        for idx in range(inicio_lote, fin_lote)
                    ]
                    lote_resultados: list[tuple[int, bytes, Optional[str], Optional[str], str]] = []
                    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
                        futures = [
                            executor.submit(_worker_ocr_pdf_pil, idx, img_pil)
                            for idx, img_pil in lote_imgs
                        ]
                        for future in concurrent.futures.as_completed(futures):
                            _check_cancel(cancel_event)
                            res_pag = future.result()
                            lote_resultados.append(res_pag)
                            completadas_pdf += 1
                            progress_fn(82 + int((completadas_pdf / max(1, total_pags)) * 10))

                            i_pag, _jb, num_factura, num_crudo, metodo = res_pag
                            candidatas_fac = facturas_por_numero.get(num_factura, []) if num_factura else []
                            num_crudo_html = html.escape(str(num_crudo)) if num_crudo is not None else "Ilegible"
                            metodo_html = html.escape(str(metodo))
                            num_fac_html = html.escape(str(num_factura)) if num_factura else ""
                            if len(candidatas_fac) == 1:
                                log_fn(
                                    f"&nbsp;&nbsp;📄 <b>[Foto PDF {i_pag + 1}/{total_pags}]</b> ({completadas_pdf}/{total_pags}) OCR detectó: "
                                    f"<span style='color:#38bdf8;'><b>{num_crudo_html}</b></span> ({metodo_html}) ➔ "
                                    f"<span style='color:#4ade80;'><b>✅ Coincide con Factura N° {num_fac_html}</b></span>"
                                )
                            elif len(candidatas_fac) > 1:
                                log_fn(
                                    f"&nbsp;&nbsp;📄 <b>[Foto PDF {i_pag + 1}/{total_pags}]</b> ({completadas_pdf}/{total_pags}) OCR detectó: "
                                    f"<b>{num_fac_html}</b> ➔ "
                                    f"<span style='color:#facc15;'>⚠️ Compartida por {len(candidatas_fac)} clientes → Pasa a Huérfanas</span>"
                                )
                            else:
                                log_fn(
                                    f"&nbsp;&nbsp;📄 <b>[Foto PDF {i_pag + 1}/{total_pags}]</b> ({completadas_pdf}/{total_pags}) OCR leyó: "
                                    f"<span style='color:#facc15;'><b>{num_crudo_html}</b></span> ➔ "
                                    f"<span style='color:#facc15;'>⚠️ Sin coincidencia → Enviada a Huérfanas</span>"
                                )
                    del lote_imgs

                    # Asignación determinista inmediata al concluir cada lote (y liberación de RAM).
                    lote_resultados.sort(key=lambda x: x[0])
                    for i, jpg_bytes, num_factura, num_crudo, _metodo in lote_resultados:
                        _check_cancel(cancel_event)
                        total_jpg_bytes += len(jpg_bytes)
                        candidatas_fac = facturas_por_numero.get(num_factura, []) if num_factura else []
                        num_fac_html = html.escape(str(num_factura)) if num_factura else ""

                        if len(candidatas_fac) > 1:
                            ruta_h = img_packer.guardar_bytes(
                                jpg_bytes, f"PDF_HUERFANA_PAG_{i + 1}", "_huerfanas", contenedor_num, ".jpg",
                                es_huerfana=True,
                            )
                            if ruta_h:
                                huerfanas_lista.append({"ruta_foto": ruta_h, "numero_ocr": num_crudo or num_factura, "fila_excel": i + 1})
                                pdf_huerfanas += 1
                            warnings.append({
                                "fila": i + 1,
                                "mensaje": (
                                    f"Página PDF {i + 1}: factura {num_factura} existe en {len(candidatas_fac)} clientes "
                                    f"distintos; enviada a huérfanas para evitar cruce."
                                ),
                            })
                        elif len(candidatas_fac) == 1:
                            fac_target = candidatas_fac[0]
                            if not fac_target["foto_factura_url"]:
                                cli_cod = fac_target["cliente"]["codigo"] or "DESCONOCIDO"
                                ruta_pdf = img_packer.guardar_bytes(jpg_bytes, f"PDF_INV_{num_factura}", cli_cod, num_factura, ".jpg")
                                fac_target["foto_factura_url"] = ruta_pdf
                                pdf_asignadas += 1
                            else:
                                ruta_h = img_packer.guardar_bytes(
                                    jpg_bytes, f"PDF_HUERFANA_PAG_{i + 1}", "_huerfanas", contenedor_num, ".jpg",
                                    es_huerfana=True,
                                )
                                if ruta_h:
                                    huerfanas_lista.append({"ruta_foto": ruta_h, "numero_ocr": num_crudo or num_factura, "fila_excel": i + 1})
                                    pdf_huerfanas += 1
                                log_fn(
                                    f"&nbsp;&nbsp;<span style='color:#facc15;'>⚠️ Factura N° <b>{num_fac_html}</b> ya tenía foto; "
                                    f"Foto PDF {i + 1} enviada a Huérfanas</span>"
                                )
                        else:
                            ruta_h = img_packer.guardar_bytes(
                                jpg_bytes, f"PDF_HUERFANA_PAG_{i + 1}", "_huerfanas", contenedor_num, ".jpg",
                                es_huerfana=True,
                            )
                            if ruta_h:
                                huerfanas_lista.append({"ruta_foto": ruta_h, "numero_ocr": num_crudo, "fila_excel": i + 1})
                                pdf_huerfanas += 1
                    del lote_resultados
            finally:
                doc.close()

            peso_prom_kb = (total_jpg_bytes / max(1, total_pags)) / 1024
            log_fn(
                f"&nbsp;&nbsp;✅ {total_pags} página(s) .JPG procesadas "
                f"(Peso promedio: <b>{peso_prom_kb:.0f} KB</b> por foto) │ "
                f"<span style='color:#4ade80;'>{pdf_asignadas} asignada(s)</span> │ "
                f"<span style='color:#facc15;'>{pdf_huerfanas} huérfana(s)</span>."
            )

            # 3B: RESCATE ESTRICTO EN EXCEL PARA FACTURAS SIN FOTO TRAS EL PDF
            facturas_sin_foto = [
                (clave, fdata) for clave, fdata in facturas_map.items()
                if not fdata.get("foto_factura_url")
            ]
            fotos_excel_derecha = img_packer.fotos_comprobante(min_col=min_col_fotos)

            if facturas_sin_foto and fotos_excel_derecha:
                log_fn(
                    f"<br><b>🔄 [RESCATE EN EXCEL] {len(facturas_sin_foto)} factura(s) quedaron sin imagen en el PDF. "
                    f"Verificando si tienen foto propia en sus filas del Excel...</b>"
                )
                medias_excel_usadas = (
                    {m for m, _ang in foto_por_factura.values() if m}
                    | medias_items_usadas
                    | {h[0] for h in fotos_huerfanas}
                )

                for clave_faltante, fac_target in facturas_sin_foto:
                    _check_cancel(cancel_event)
                    inv_faltante = fac_target["numero_factura"]
                    inv_falt_html = html.escape(str(inv_faltante))
                    rangos = rangos_filas_por_factura.get(clave_faltante, [])
                    if not rangos:
                        continue

                    # ESTRICTO: Solo revisar fotos ancladas DENTRO de las filas propias de esta factura (b_ini <= frow <= b_fin)
                    candidatas_bloque = []
                    for frow, media in fotos_excel_derecha:
                        if media in medias_excel_usadas:
                            continue
                        for b_ini, b_fin in rangos:
                            if b_ini <= frow <= b_fin:
                                candidatas_bloque.append((abs(frow - b_fin), frow, media))
                                break

                    if not candidatas_bloque:
                        log_fn(f"&nbsp;&nbsp;ℹ️ Factura N° <b>{inv_falt_html}</b>: No tiene foto en sus filas del Excel ({rangos[0][0]+1}-{rangos[-1][1]+1}), ignorada.")
                        continue

                    candidatas_bloque.sort(key=lambda x: x[0])
                    media_elegida = None
                    ang_rescate = 0
                    metodo_rescate = ""

                    # ÚNICAMENTE asignar si el OCR confirma que la foto pertenece a inv_faltante
                    extra_rescate = (
                        ()
                        if (enderezar_guia and intensidad_eff == ESCANEO_INTENSIDAD_DEFAULT)
                        else (True, enderezar_guia, intensidad_eff)
                    )
                    for _dist, frow, media in candidatas_bloque:
                        _check_cancel(cancel_event)
                        _, _, num_final, num_crudo, met_ocr, ang_cand = _procesar_una_foto(
                            img_packer._file_bytes, media, frow, cierres_esperados, *extra_rescate
                        )
                        if num_final == inv_faltante:
                            media_elegida = media
                            ang_rescate = ang_cand
                            metodo_rescate = f"Confirmada por OCR en fila {frow + 1} ({html.escape(str(met_ocr))})"
                            break
                        else:
                            num_crudo_html = html.escape(str(num_crudo)) if num_crudo is not None else "Ilegible"
                            log_fn(
                                f"&nbsp;&nbsp;⏭️ Factura N° <b>{inv_falt_html}</b>: Foto en fila {frow + 1} descartada "
                                f"(OCR leyó '{num_crudo_html}', no coincide con {inv_falt_html})."
                            )

                    if media_elegida:
                        cli_cod = fac_target["cliente"]["codigo"] or "DESCONOCIDO"
                        ruta_rescate = img_packer.guardar(
                            media_elegida, f"INV_{inv_faltante}", cli_cod, inv_faltante,
                            rotar_angulo=ang_rescate, escanear_factura=True,
                        )
                        if ruta_rescate:
                            fac_target["foto_factura_url"] = ruta_rescate
                            medias_excel_usadas.add(media_elegida)
                            log_fn(
                                f"&nbsp;&nbsp;🎉 <b>[Rescate Excel]</b> Factura N° <b>{inv_falt_html}</b> ➔ "
                                f"<span style='color:#4ade80;'><b>✅ Imagen recuperada del Excel ({metodo_rescate})</b></span>"
                            )

        except ProcesoCanceladoError:
            raise
        except Exception as e:
            log_fn(f"<span style='color:#f87171;'>❌ Error procesando PDF adjunto: {html.escape(str(e))}</span>")

    if huerfanas_lista:
        warnings.append({"fila": -1, "mensaje": f"{len(huerfanas_lista)} foto(s) huérfanas."})

    _check_cancel(cancel_event)
    progress_fn(95)
    facturas_lista = list(facturas_map.values())
    total_articulos = sum(len(f["items"]) for f in facturas_lista)
    total_notas = sum(1 for f in facturas_lista if f.get("notas_faltante"))

    manifest_data = {
        "import_hash": file_hash,
        "contenedor": {"numero_interno": contenedor_num, "serial": serial_contenedor},
        "stats": {
            "filas_leidas": filas_leidas, "duplicados_saltados": duplicados_saltados,
            "errores": errores, "warnings": warnings,
        },
        "facturas": facturas_lista,
        "huerfanas": huerfanas_lista,
    }

    if not output_zip_path.lower().endswith(".zip"):
        output_zip_path = f"{output_zip_path}.zip"

    manifest_bytes = json.dumps(manifest_data, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
    total_entries = 1 + len(img_packer.archivos_zip)
    if total_entries > MAX_ZIP_ENTRIES:
        raise ValueError(
            f"El paquete contiene {total_entries} archivos y supera el máximo permitido ({MAX_ZIP_ENTRIES})."
        )
    if len(manifest_bytes) > MAX_ZIP_ENTRY_BYTES:
        raise ValueError(
            f"manifest.json ({len(manifest_bytes) / (1024 * 1024):.1f} MB) supera el máximo por archivo "
            f"({MAX_ZIP_ENTRY_BYTES // (1024 * 1024)} MB)."
        )
    total_uncompressed = len(manifest_bytes)
    for ruta_rel, img_bytes in img_packer.archivos_zip.items():
        if len(img_bytes) > MAX_ZIP_ENTRY_BYTES:
            raise ValueError(
                f"La imagen '{ruta_rel}' ({len(img_bytes) / (1024 * 1024):.1f} MB) supera el máximo por archivo "
                f"({MAX_ZIP_ENTRY_BYTES // (1024 * 1024)} MB)."
            )
        total_uncompressed += len(img_bytes)
    if total_uncompressed > MAX_ZIP_UNCOMPRESSED_BYTES:
        raise ValueError(
            f"El tamaño descomprimido del paquete ({total_uncompressed / (1024 * 1024):.1f} MB) "
            f"supera el límite del servidor ({MAX_ZIP_UNCOMPRESSED_BYTES // (1024 * 1024)} MB)."
        )

    tmp_zip_path = f"{output_zip_path}.tmp"
    try:
        with zipfile.ZipFile(tmp_zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            zout.writestr("manifest.json", manifest_bytes)
            for ruta_rel, img_bytes in img_packer.archivos_zip.items():
                zout.writestr(ruta_rel, img_bytes)
        zip_size = os.path.getsize(tmp_zip_path)
        if zip_size > MAX_ZIP_BYTES:
            raise ValueError(
                f"El paquete ZIP generado ({zip_size / (1024 * 1024):.1f} MB) "
                f"supera el límite del servidor ({MAX_ZIP_BYTES // (1024 * 1024)} MB)."
            )
        os.replace(tmp_zip_path, output_zip_path)
    except Exception:
        if os.path.exists(tmp_zip_path):
            try:
                os.remove(tmp_zip_path)
            except OSError:
                pass
        raise

    progress_fn(100)
    log_esc = (
        f" │ ✨ <b>Facturas Excel (CamScanner):</b> {img_packer.fotos_escaneadas}"
        if img_packer.fotos_escaneadas > 0
        else ""
    )
    log_fn(
        f"<br><span style='color:#4ade80; font-size:13px;'><b>🎉 ¡PAQUETE GENERADO CON ÉXITO!</b></span><br>"
        f"&nbsp;&nbsp;📁 <b>Archivo:</b> {html.escape(output_zip_path)}<br>"
        f"&nbsp;&nbsp;🧾 <b>Facturas:</b> {len(facturas_lista)} │ 📦 <b>Ítems:</b> {total_articulos} │ "
        f"📝 <b>Con Notas:</b> {total_notas} │ 🖼️ <b>Imágenes:</b> {len(img_packer.archivos_zip)} │ ⚠️ <b>Huérfanas:</b> {len(huerfanas_lista)}{log_esc}"
    )

    return {
        "zip_path": output_zip_path, "facturas": len(facturas_lista),
        "articulos": total_articulos, "notas": total_notas,
        "imagenes": len(img_packer.archivos_zip), "huerfanas": len(huerfanas_lista),
        "fotos_escaneadas": img_packer.fotos_escaneadas,
    }


# ═══════════════════════════════════════════════════════════════════
#  WORKER THREAD Y VENTANA PYSIDE6
# ═══════════════════════════════════════════════════════════════════
if _HAS_PYSIDE6:
    class ProcesadorWorker(QThread):
        log_signal = Signal(str)
        progress_signal = Signal(int)
        finished_signal = Signal(dict)
        error_signal = Signal(str)

        def __init__(
            self, excel_path: str, contenedor: str, usar_ocr_excel: bool,
            pdf_path: Optional[str], output_zip: str, subir_servidor: bool,
            server_url: str, username: str, password: str,
            deepseek_api_key: Optional[str] = None,
            modo_escaneo: str = ESCANEO_MODO_DEFAULT,
            enderezar_guia: bool = True,
            intensidad_escaneo: int = ESCANEO_INTENSIDAD_DEFAULT,
        ):
            super().__init__()
            self.excel_path = excel_path
            self.contenedor = contenedor
            self.usar_ocr_excel = usar_ocr_excel
            self.pdf_path = pdf_path
            self.output_zip = output_zip
            self.subir_servidor = subir_servidor
            self.server_url = server_url.rstrip("/")
            self.username = username
            self.password = password
            self.deepseek_api_key = deepseek_api_key
            self.modo_escaneo = modo_escaneo
            self.enderezar_guia = enderezar_guia
            self.intensidad_escaneo = intensidad_escaneo
            self._cancel_event = threading.Event()

        def cancelar(self):
            self._cancel_event.set()

        def run(self):
            try:
                res = ejecutar_preprocesamiento(
                    excel_path=self.excel_path, contenedor_manual=self.contenedor,
                    procesar_fotos_comprobantes=self.usar_ocr_excel, pdf_path=self.pdf_path,
                    output_zip_path=self.output_zip, log_fn=self.log_signal.emit,
                    progress_fn=self.progress_signal.emit,
                    deepseek_api_key=self.deepseek_api_key,
                    cancel_event=self._cancel_event,
                    modo_escaneo=self.modo_escaneo,
                    enderezar_guia=self.enderezar_guia,
                    intensidad_escaneo=self.intensidad_escaneo,
                )

                if self.subir_servidor:
                    _check_cancel(self._cancel_event)
                    if requests is None:
                        raise RuntimeError("El paquete 'requests' no está instalado para subir al servidor.")
                    self.log_signal.emit(f"<br>🌐 <b>Conectando al servidor {html.escape(self.server_url)}...</b>")
                    resp_login = requests.post(
                        f"{self.server_url}/api/auth/login",
                        data={"username": self.username, "password": self.password}, timeout=30,
                    )
                    if resp_login.status_code != 200:
                        raise ValueError(f"Error de Login en servidor ({resp_login.status_code}): {resp_login.text[:300]}")

                    try:
                        datos_login = resp_login.json()
                    except ValueError:
                        raise ValueError(
                            f"Respuesta de login inválida (no JSON, HTTP {resp_login.status_code}): {resp_login.text[:200]}"
                        )
                    token = datos_login.get("access_token") if isinstance(datos_login, dict) else None
                    if not isinstance(token, str) or not token.strip():
                        raise ValueError("El servidor no devolvió un access_token válido.")
                    self.log_signal.emit("🔐 Autenticación exitosa. Subiendo paquete .ZIP...")

                    _check_cancel(self._cancel_event)
                    zip_final = res.get("zip_path") or self.output_zip
                    with open(zip_final, "rb") as fzip:
                        resp_up = requests.post(
                            f"{self.server_url}/api/inventario/upload-paquete/",
                            headers={"Authorization": f"Bearer {token.strip()}"},
                            files={"file": (os.path.basename(zip_final), fzip, "application/zip")},
                            timeout=300,
                        )
                    if resp_up.status_code != 200:
                        raise ValueError(f"Error al subir paquete ({resp_up.status_code}): {resp_up.text[:300]}")

                    try:
                        datos_srv = resp_up.json()
                    except ValueError:
                        raise ValueError(
                            f"Respuesta de subida inválida (no JSON, HTTP {resp_up.status_code}): {resp_up.text[:200]}"
                        )
                    msg_srv = datos_srv.get("mensaje") if isinstance(datos_srv, dict) else str(datos_srv)
                    self.log_signal.emit(f"<span style='color:#4ade80;'><b>🚀 ¡SUBIDA EXITOSA!: {html.escape(str(msg_srv))}</b></span>")
                    res["subido_servidor"] = True

                self.finished_signal.emit(res)
            except ProcesoCanceladoError:
                self.error_signal.emit("Procesamiento cancelado por el usuario.")
            except Exception as e:
                self.error_signal.emit(str(e))


    class DialogoVistaPreviaEscaneo(QDialog):
        def __init__(
            self,
            file_bytes: bytes,
            fotos: list[tuple[int, str]],
            modo: str = ESCANEO_MODO_DEFAULT,
            enderezar: bool = True,
            intensidad: int = ESCANEO_INTENSIDAD_DEFAULT,
            parent=None,
        ):
            super().__init__(parent)
            self.setWindowTitle("👁️ Vista Previa CamScanner — Facturas del Excel (Original vs Escaneada)")
            self.resize(860, 580)
            self.file_bytes = file_bytes
            self.fotos = fotos
            self.indice = 0
            self.ultima_orig_np = None
            self.ultima_proc_np = None

            layout = QVBoxLayout(self)
            layout.setSpacing(10)

            fila_ctrl = QHBoxLayout()
            fila_ctrl.addWidget(QLabel("Modo:"))
            self.combo_modo = QComboBox()
            self.combo_modo.addItem("CamScanner Color (Realce Mágico)", "color")
            self.combo_modo.addItem("CamScanner Alto Contraste (B/N)", "bw")
            self.combo_modo.addItem("Original (Sin filtro)", "original")
            idx_m = self.combo_modo.findData(modo)
            if idx_m >= 0:
                self.combo_modo.setCurrentIndex(idx_m)
            fila_ctrl.addWidget(self.combo_modo)

            self.chk_enderezar = QCheckBox("Enderezar guía")
            self.chk_enderezar.setChecked(bool(enderezar))
            fila_ctrl.addWidget(self.chk_enderezar)

            fila_ctrl.addSpacing(10)
            fila_ctrl.addWidget(QLabel("Contraste:"))
            self.slider_intensidad = QSlider(Qt.Horizontal)
            self.slider_intensidad.setRange(15, 90)
            self.slider_intensidad.setValue(max(15, min(90, int(intensidad))))
            self.slider_intensidad.setFixedWidth(130)
            self.lbl_intensidad = QLabel(f"{self.slider_intensidad.value()}%")
            fila_ctrl.addWidget(self.slider_intensidad)
            fila_ctrl.addWidget(self.lbl_intensidad)
            fila_ctrl.addStretch()
            layout.addLayout(fila_ctrl)

            fila_prev = QHBoxLayout()
            grp_orig = QGroupBox("Original (del Excel)")
            lay_o = QVBoxLayout(grp_orig)
            self.lbl_orig = QLabel("Original")
            self.lbl_orig.setAlignment(Qt.AlignCenter)
            self.lbl_orig.setFrameShape(QFrame.StyledPanel)
            self.lbl_orig.setMinimumSize(320, 280)
            lay_o.addWidget(self.lbl_orig)

            grp_proc = QGroupBox("Escaneada (CamScanner)")
            lay_p = QVBoxLayout(grp_proc)
            self.lbl_proc = QLabel("Escaneada")
            self.lbl_proc.setAlignment(Qt.AlignCenter)
            self.lbl_proc.setFrameShape(QFrame.StyledPanel)
            self.lbl_proc.setMinimumSize(320, 280)
            lay_p.addWidget(self.lbl_proc)

            fila_prev.addWidget(grp_orig, 1)
            fila_prev.addWidget(grp_proc, 1)
            layout.addLayout(fila_prev, 1)

            fila_nav = QHBoxLayout()
            self.btn_anterior = QPushButton("◀ Anterior")
            self.btn_anterior.clicked.connect(lambda: self._cambiar_indice(-1))
            self.lbl_info = QLabel("")
            self.lbl_info.setAlignment(Qt.AlignCenter)
            self.btn_siguiente = QPushButton("Siguiente ▶")
            self.btn_siguiente.clicked.connect(lambda: self._cambiar_indice(1))
            self.btn_aplicar = QPushButton("✅ Aplicar configuración")
            self.btn_aplicar.clicked.connect(self.accept)

            fila_nav.addWidget(self.btn_anterior)
            fila_nav.addWidget(self.lbl_info, 1)
            fila_nav.addWidget(self.btn_siguiente)
            fila_nav.addSpacing(16)
            fila_nav.addWidget(self.btn_aplicar)
            layout.addLayout(fila_nav)

            self.combo_modo.currentIndexChanged.connect(self._actualizar_preview)
            self.chk_enderezar.toggled.connect(self._actualizar_preview)
            self.slider_intensidad.valueChanged.connect(self._al_cambiar_intensidad)

            self._actualizar_preview()

        def _al_cambiar_intensidad(self, valor: int):
            self.lbl_intensidad.setText(f"{valor}%")
            self._actualizar_preview()

        def _cambiar_indice(self, delta: int):
            if not self.fotos:
                return
            self.indice = max(0, min(len(self.fotos) - 1, self.indice + delta))
            self._actualizar_preview()

        def parametros_seleccionados(self) -> tuple[str, bool, int]:
            return (
                str(self.combo_modo.currentData() or ESCANEO_MODO_DEFAULT),
                bool(self.chk_enderezar.isChecked()),
                int(self.slider_intensidad.value()),
            )

        def _actualizar_preview(self):
            modo_act = str(self.combo_modo.currentData() or ESCANEO_MODO_DEFAULT)
            self.slider_intensidad.setEnabled(modo_act != "original")

            total = len(self.fotos)
            self.btn_anterior.setEnabled(self.indice > 0)
            self.btn_siguiente.setEnabled(self.indice + 1 < total)
            if total == 0:
                self.lbl_info.setText("Sin imágenes de facturas disponibles")
                return

            row_idx, media_name = self.fotos[self.indice]
            self.lbl_info.setText(
                f"Factura {self.indice + 1} de {total} │ Fila Excel {row_idx + 1} ({os.path.basename(media_name)})"
            )
            try:
                with zipfile.ZipFile(io.BytesIO(self.file_bytes)) as z:
                    raw_bytes = z.read(media_name)
            except Exception as e:
                self.lbl_orig.setText(f"Error leyendo imagen: {e}")
                self.lbl_proc.setText("No disponible")
                return

            self.ultima_orig_np = _decodificar_bgr_con_rotacion(raw_bytes)
            _, self.ultima_proc_np = procesar_camscanner(
                raw_bytes,
                modo=modo_act,
                enderezar=self.chk_enderezar.isChecked(),
                intensidad=self.slider_intensidad.value(),
                formato_salida=".jpg",
                calidad_jpg=88,
            )
            self._refrescar_pixmaps()

        def _refrescar_pixmaps(self):
            if self.ultima_orig_np is not None:
                pix_o = numpy_a_qpixmap(
                    self.ultima_orig_np,
                    max(220, self.lbl_orig.width() - 12),
                    max(180, self.lbl_orig.height() - 12),
                )
                if pix_o is not None:
                    self.lbl_orig.setPixmap(pix_o)
            if self.ultima_proc_np is not None:
                pix_p = numpy_a_qpixmap(
                    self.ultima_proc_np,
                    max(220, self.lbl_proc.width() - 12),
                    max(180, self.lbl_proc.height() - 12),
                )
                if pix_p is not None:
                    self.lbl_proc.setPixmap(pix_p)

        def resizeEvent(self, event):
            super().resizeEvent(event)
            self._refrescar_pixmaps()


    class VentanaProcesadorLocal(QMainWindow):
        def __init__(self):
            super().__init__()
            self.setWindowTitle("🚛 WMS Barquisimeto — Pre-Procesador Local v3 (OCR Multi-Orientación & Escáner CamScanner)")
            self.resize(920, 810)
            self.worker: Optional[ProcesadorWorker] = None
            self._ultimo_contenedor_auto = ""

            central = QWidget()
            self.setCentralWidget(central)
            layout = QVBoxLayout(central)
            layout.setSpacing(12)

            titulo = QLabel("📦 Pre-Procesador Local de Manifiestos China (v3)")
            titulo.setFont(QFont("Segoe UI", 15, QFont.Bold))
            subtitulo = QLabel("Extrae Cajas, Pesos, CBM, Notas, aplica Realce Mágico CamScanner a facturas del Excel y ejecuta OCR Multi-Orientación.")
            subtitulo.setStyleSheet("color: #475569;")
            layout.addWidget(titulo)
            layout.addWidget(subtitulo)

            grp_archivos = QGroupBox("1. Datos del Manifiesto")
            form_arch = QFormLayout(grp_archivos)

            self.input_contenedor = QLineEdit()
            self.input_contenedor.setPlaceholderText("Ej: 261, 262, 79, 80...")
            form_arch.addRow("N° Contenedor Interno *:", self.input_contenedor)

            fila_excel = QHBoxLayout()
            self.input_excel = QLineEdit()
            self.input_excel.setReadOnly(True)
            btn_excel = QPushButton("📊 Buscar Excel...")
            btn_excel.clicked.connect(self.seleccionar_excel)
            fila_excel.addWidget(self.input_excel)
            fila_excel.addWidget(btn_excel)
            form_arch.addRow("Archivo Excel (.xlsx) *:", fila_excel)

            fila_pdf = QHBoxLayout()
            self.input_pdf = QLineEdit()
            self.input_pdf.setReadOnly(True)
            self.input_pdf.setPlaceholderText("(Opcional) v3 — OCR Multi-Orientación 0°/90°/180°/270° + Rescate estricto en Excel")
            btn_pdf = QPushButton("📄 Buscar PDF...")
            btn_pdf.clicked.connect(self.seleccionar_pdf)
            btn_limpiar_pdf = QPushButton("✖")
            btn_limpiar_pdf.setFixedWidth(32)
            btn_limpiar_pdf.clicked.connect(self.limpiar_pdf)
            fila_pdf.addWidget(self.input_pdf)
            fila_pdf.addWidget(btn_pdf)
            fila_pdf.addWidget(btn_limpiar_pdf)
            form_arch.addRow("PDF Comprobantes:", fila_pdf)

            self.chk_ocr_excel = QCheckBox("Extraer fotos de facturas (comprobantes) incrustadas en el Excel mediante OCR")
            self.chk_ocr_excel.setChecked(True)
            form_arch.addRow("", self.chk_ocr_excel)

            self._ultima_api_key_guardada = ""
            self.input_deepseek_key = QLineEdit()
            self.input_deepseek_key.setEchoMode(QLineEdit.Password)
            self.input_deepseek_key.setStyleSheet("QLineEdit { lineedit-password-character: 42; }")
            self.input_deepseek_key.setPlaceholderText(
                "Pega tu DeepSeek API Key (se guarda automáticamente en .env)"
            )
            api_key_inicial = (os.getenv(DEEPSEEK_API_KEY_ENV) or "").strip()
            if (
                api_key_inicial
                and api_key_inicial != _DEEPSEEK_PLACEHOLDER
                and set(api_key_inicial) != {"*"}
            ):
                self.input_deepseek_key.setText(api_key_inicial)
                self._ultima_api_key_guardada = api_key_inicial

            self._timer_guardar_api_key = QTimer(self)
            self._timer_guardar_api_key.setSingleShot(True)
            self._timer_guardar_api_key.setInterval(400)
            self._timer_guardar_api_key.timeout.connect(self._guardar_api_key_auto)
            self.input_deepseek_key.textEdited.connect(self._programar_guardado_api_key)
            self.input_deepseek_key.editingFinished.connect(self._guardar_api_key_auto)

            form_arch.addRow("DeepSeek API Key:", self.input_deepseek_key)
            layout.addWidget(grp_archivos)

            grp_escaneo = QGroupBox("2. Escaneo de Facturas del Excel (Estilo CamScanner)")
            lay_escaneo = QHBoxLayout(grp_escaneo)
            lay_escaneo.addWidget(QLabel("Modo:"))
            self.combo_modo_escaneo = QComboBox()
            self.combo_modo_escaneo.addItem("CamScanner Color (Realce Mágico)", "color")
            self.combo_modo_escaneo.addItem("CamScanner Alto Contraste (B/N)", "bw")
            self.combo_modo_escaneo.addItem("Original (Sin filtro)", "original")
            self.combo_modo_escaneo.currentIndexChanged.connect(self.actualizar_estado_escaneo)
            lay_escaneo.addWidget(self.combo_modo_escaneo)

            self.chk_enderezar_guia = QCheckBox("Enderezar guía")
            self.chk_enderezar_guia.setChecked(True)
            lay_escaneo.addWidget(self.chk_enderezar_guia)

            lay_escaneo.addSpacing(8)
            lay_escaneo.addWidget(QLabel("Contraste:"))
            self.slider_intensidad_escaneo = QSlider(Qt.Horizontal)
            self.slider_intensidad_escaneo.setRange(15, 90)
            self.slider_intensidad_escaneo.setValue(ESCANEO_INTENSIDAD_DEFAULT)
            self.slider_intensidad_escaneo.setFixedWidth(110)
            self.lbl_intensidad_escaneo = QLabel(f"{ESCANEO_INTENSIDAD_DEFAULT}%")
            self.slider_intensidad_escaneo.valueChanged.connect(
                lambda v: self.lbl_intensidad_escaneo.setText(f"{v}%")
            )
            lay_escaneo.addWidget(self.slider_intensidad_escaneo)
            lay_escaneo.addWidget(self.lbl_intensidad_escaneo)

            lay_escaneo.addStretch()
            self.btn_preview_escaneo = QPushButton("👁️ Vista previa (1ª factura)")
            self.btn_preview_escaneo.clicked.connect(self.mostrar_vista_previa_escaneo)
            lay_escaneo.addWidget(self.btn_preview_escaneo)
            self.actualizar_estado_escaneo()
            layout.addWidget(grp_escaneo)

            grp_srv = QGroupBox("3. Subida Automática al Servidor (Opcional)")
            form_srv = QFormLayout(grp_srv)

            self.chk_subir_auto = QCheckBox("Subir el paquete .ZIP automáticamente al servidor al finalizar")
            self.chk_subir_auto.setChecked(False)
            self.chk_subir_auto.toggled.connect(self.toggle_campos_servidor)
            form_srv.addRow("", self.chk_subir_auto)

            url_inicial_raw = (os.getenv(WMS_SERVER_URL_ENV) or "").strip().rstrip("/")
            url_inicial = normalizar_server_url(url_inicial_raw) or url_inicial_raw
            self._ultima_url_guardada = url_inicial
            self.input_url = QLineEdit(url_inicial)
            self.input_url.setPlaceholderText("Ej: https://dafang.felgve.com (se guarda automáticamente en .env)")
            self._timer_guardar_url = QTimer(self)
            self._timer_guardar_url.setSingleShot(True)
            self._timer_guardar_url.setInterval(500)
            self._timer_guardar_url.timeout.connect(self._guardar_url_auto)
            self.input_url.textEdited.connect(self._programar_guardado_url)
            self.input_url.editingFinished.connect(
                lambda: self._guardar_url_auto(mostrar_aviso_invalida=True, normalizar_input=True)
            )

            self.input_user = QLineEdit(os.getenv("WMS_USERNAME", ""))
            self.input_user.setPlaceholderText("Usuario autorizado")
            self.input_pass = QLineEdit()
            self.input_pass.setPlaceholderText("Contraseña del usuario")
            self.input_pass.setEchoMode(QLineEdit.Password)

            form_srv.addRow("URL del Backend:", self.input_url)
            form_srv.addRow("Usuario:", self.input_user)
            form_srv.addRow("Contraseña:", self.input_pass)
            self.toggle_campos_servidor(False)
            layout.addWidget(grp_srv)

            self.btn_procesar = QPushButton("🚀 PROCESAR Y GENERAR PAQUETE .ZIP")
            self.btn_procesar.setMinimumHeight(45)
            self.btn_procesar.setFont(QFont("Segoe UI", 11, QFont.Bold))
            self.btn_procesar.setStyleSheet(
                "QPushButton { background-color: #0284c7; color: white; border-radius: 6px; }"
                "QPushButton:hover { background-color: #0369a1; }"
                "QPushButton:disabled { background-color: #94a3b8; }"
            )
            self.btn_procesar.clicked.connect(self.iniciar_proceso)
            layout.addWidget(self.btn_procesar)

            self.progress_bar = QProgressBar()
            self.progress_bar.setValue(0)
            layout.addWidget(self.progress_bar)

            lbl_log = QLabel("📋 Registro de Actividad en Tiempo Real:")
            lbl_log.setFont(QFont("Segoe UI", 10, QFont.Bold))
            layout.addWidget(lbl_log)

            self.txt_log = QTextEdit()
            self.txt_log.setReadOnly(True)
            self.txt_log.setFont(QFont("Monospace", 9))
            self.txt_log.setStyleSheet("background-color: #0f172a; color: #e2e8f0; padding: 10px; border-radius: 8px;")
            layout.addWidget(self.txt_log)

            if not _OCR_AVAILABLE:
                self.agregar_log("<span style='color:#facc15;'>⚠️ ADVERTENCIA: Tesseract OCR no fue detectado en el sistema.</span>")
            else:
                self.agregar_log(f"<span style='color:#4ade80;'>✅ Motor Tesseract OCR listo en: {html.escape(str(_TESSERACT_BIN))}</span>")

            if _HAS_CV2:
                self.agregar_log(
                    "<span style='color:#4ade80;'>✅ Motor CamScanner (OpenCV) listo para realzar fotos de facturas del Excel.</span>"
                )
            else:
                self.agregar_log(
                    "<span style='color:#facc15;'>⚠️ OpenCV (cv2) no detectado: las fotos de facturas del Excel "
                    "se guardarán sin filtro CamScanner.</span>"
                )

            if self._ultima_api_key_guardada:
                self.agregar_log("<span style='color:#38bdf8;'>✅ DeepSeek API key cargada (oculta como ****).</span>")
            elif os.getenv(DEEPSEEK_API_KEY_ENV):
                self.agregar_log("<span style='color:#38bdf8;'>✅ DeepSeek API key detectada en el entorno.</span>")
            else:
                self.agregar_log(
                    "<span style='color:#facc15;'>ℹ️ DeepSeek API key no detectada. "
                    "Puedes pegarla arriba para guardarla automáticamente en .env.</span>"
                )
            if self._ultima_url_guardada:
                self.agregar_log(
                    f"<span style='color:#38bdf8;'>🌐 URL del backend cargada desde .env: "
                    f"{html.escape(self._ultima_url_guardada)}</span>"
                )

        def _programar_guardado_api_key(self, texto: str):
            limpia = (texto or "").strip()
            if len(limpia) >= 10 and limpia != self._ultima_api_key_guardada:
                self._timer_guardar_api_key.start()
            else:
                self._timer_guardar_api_key.stop()

        def _guardar_api_key_auto(self, *, forzar: bool = False):
            self._timer_guardar_api_key.stop()
            key = self.input_deepseek_key.text().strip()
            if not key or (key == self._ultima_api_key_guardada and os.path.isfile(ENV_FILE_PATH)):
                return
            if not forzar and len(key) < 10:
                return
            try:
                if guardar_deepseek_api_key_en_env(key, ENV_FILE_PATH):
                    self._ultima_api_key_guardada = key
                    self.agregar_log(
                        "<span style='color:#38bdf8;'>💾 DeepSeek API key guardada automáticamente en .env</span>"
                    )
                    if normalizar_server_url(self.input_url.text()) is not None:
                        self._guardar_url_auto()
            except OSError as e:
                self.agregar_log(
                    f"<span style='color:#facc15;'>⚠️ No se pudo guardar .env: {html.escape(str(e))}</span>"
                )

        def _programar_guardado_url(self, texto: str):
            norm = normalizar_server_url(texto)
            if norm and (norm != self._ultima_url_guardada or not os.path.isfile(ENV_FILE_PATH)):
                self._timer_guardar_url.start()
            else:
                self._timer_guardar_url.stop()

        def _guardar_url_auto(self, *, mostrar_aviso_invalida: bool = False, normalizar_input: bool = False):
            self._timer_guardar_url.stop()
            cruda = self.input_url.text().strip()
            if not cruda:
                return
            normalizada = normalizar_server_url(cruda)
            if normalizada is None:
                if mostrar_aviso_invalida:
                    self.agregar_log(
                        "<span style='color:#facc15;'>⚠️ URL del backend inválida "
                        "(ejemplo válido: https://dafang.felgve.com). No se guardó en .env.</span>"
                    )
                return
            if normalizar_input and cruda != normalizada:
                self.input_url.setText(normalizada)
            if normalizada == self._ultima_url_guardada and os.path.isfile(ENV_FILE_PATH):
                return
            try:
                if guardar_server_url_en_env(normalizada, ENV_FILE_PATH):
                    self._ultima_url_guardada = normalizada
                    self.agregar_log(
                        f"<span style='color:#38bdf8;'>💾 URL del backend guardada automáticamente en .env: "
                        f"{html.escape(normalizada)}</span>"
                    )
            except OSError as e:
                self.agregar_log(
                    f"<span style='color:#facc15;'>⚠️ No se pudo guardar URL en .env: {html.escape(str(e))}</span>"
                )

        def actualizar_estado_escaneo(self):
            if not _HAS_CV2:
                self.combo_modo_escaneo.setEnabled(False)
                self.chk_enderezar_guia.setEnabled(False)
                self.slider_intensidad_escaneo.setEnabled(False)
                self.btn_preview_escaneo.setEnabled(False)
                aviso = "Instala opencv-python y numpy para habilitar el realce estilo CamScanner."
                self.combo_modo_escaneo.setToolTip(aviso)
                self.btn_preview_escaneo.setToolTip(aviso)
                return
            es_original = self.combo_modo_escaneo.currentData() == "original"
            self.slider_intensidad_escaneo.setEnabled(not es_original)

        def mostrar_vista_previa_escaneo(self):
            if not _HAS_CV2:
                QMessageBox.warning(
                    self, "OpenCV no disponible",
                    "Instala opencv-python y numpy para previsualizar y aplicar el escáner estilo CamScanner.",
                )
                return
            excel_path = self.input_excel.text().strip()
            if not excel_path or not os.path.isfile(excel_path):
                QMessageBox.warning(
                    self, "Excel requerido",
                    "Primero selecciona un archivo Excel válido para previsualizar sus fotos de facturas.",
                )
                return
            try:
                file_bytes, fotos = obtener_fotos_factura_preview_excel(excel_path)
            except Exception as e:
                QMessageBox.critical(self, "Error leyendo Excel", str(e))
                return
            if not fotos:
                QMessageBox.information(
                    self, "Sin fotos de facturas",
                    "No se encontraron imágenes incrustadas de comprobantes en este Excel.",
                )
                return

            dlg = DialogoVistaPreviaEscaneo(
                file_bytes=file_bytes,
                fotos=fotos,
                modo=str(self.combo_modo_escaneo.currentData() or ESCANEO_MODO_DEFAULT),
                enderezar=self.chk_enderezar_guia.isChecked(),
                intensidad=self.slider_intensidad_escaneo.value(),
                parent=self,
            )
            if dlg.exec() == QDialog.Accepted:
                modo_sel, end_sel, int_sel = dlg.parametros_seleccionados()
                idx_sel = self.combo_modo_escaneo.findData(modo_sel)
                if idx_sel >= 0:
                    self.combo_modo_escaneo.setCurrentIndex(idx_sel)
                self.chk_enderezar_guia.setChecked(end_sel)
                self.slider_intensidad_escaneo.setValue(int_sel)
                self.actualizar_estado_escaneo()
                self.agregar_log(
                    f"<span style='color:#38bdf8;'>👁️ Configuración CamScanner aplicada: modo={html.escape(modo_sel)}, "
                    f"enderezar={'Sí' if end_sel else 'No'}, contraste={int_sel}%.</span>"
                )

        def toggle_campos_servidor(self, activo: bool):
            self.input_user.setEnabled(activo)
            self.input_pass.setEnabled(activo)

        def seleccionar_excel(self):
            ruta, _ = QFileDialog.getOpenFileName(self, "Seleccionar Manifiesto Excel", "", "Archivos Excel (*.xlsx *.xlsm)")
            if ruta:
                self.input_excel.setText(ruta)
                cont_auto = extraer_contenedor_parentesis(ruta)
                if cont_auto:
                    cont_actual = self.input_contenedor.text().strip()
                    if not cont_actual or cont_actual == self._ultimo_contenedor_auto:
                        self.input_contenedor.setText(cont_auto)
                        self._ultimo_contenedor_auto = cont_auto

        def seleccionar_pdf(self):
            ruta, _ = QFileDialog.getOpenFileName(self, "Seleccionar PDF de Comprobantes", "", "Archivos PDF (*.pdf)")
            if ruta:
                self.input_pdf.setText(ruta)
                self.chk_ocr_excel.setChecked(False)

        def limpiar_pdf(self):
            self.input_pdf.clear()
            self.chk_ocr_excel.setChecked(True)

        def agregar_log(self, texto_html: str):
            self.txt_log.append(texto_html)
            cursor = self.txt_log.textCursor()
            cursor.movePosition(QTextCursor.End)
            self.txt_log.setTextCursor(cursor)
            self.txt_log.ensureCursorVisible()

        def iniciar_proceso(self):
            contenedor = self.input_contenedor.text().strip()
            excel_path = self.input_excel.text().strip()
            pdf_path = self.input_pdf.text().strip() or None

            if not contenedor or not excel_path:
                QMessageBox.warning(self, "Datos incompletos", "Por favor ingresa el N° de Contenedor y selecciona el Excel.")
                return

            self._guardar_api_key_auto(forzar=True)
            self._guardar_url_auto(mostrar_aviso_invalida=True, normalizar_input=True)

            subir_srv = self.chk_subir_auto.isChecked()
            srv_url = normalizar_server_url(self.input_url.text()) or self.input_url.text().strip().rstrip("/")
            srv_user = self.input_user.text().strip()
            srv_pass = self.input_pass.text()
            if subir_srv and (not srv_url or not srv_user or not srv_pass):
                QMessageBox.warning(
                    self, "Credenciales incompletas",
                    "Si activas la subida automática debes indicar URL del backend, usuario y contraseña.",
                )
                return

            carpeta_base = os.path.dirname(excel_path)
            nombre_sugerido = os.path.join(carpeta_base, f"paquete_contenedor_{contenedor.upper()}.zip")
            output_zip, _ = QFileDialog.getSaveFileName(self, "Guardar Paquete Pre-procesado (.zip)", nombre_sugerido, "Archivo ZIP (*.zip)")
            if not output_zip:
                return
            if not output_zip.lower().endswith(".zip"):
                output_zip = f"{output_zip}.zip"

            self.btn_procesar.setEnabled(False)
            self.progress_bar.setValue(0)
            self.txt_log.clear()
            self.agregar_log(f"⏳ <b>Iniciando procesamiento para el contenedor {html.escape(contenedor.upper())}...</b>")

            self.worker = ProcesadorWorker(
                excel_path=excel_path, contenedor=contenedor,
                usar_ocr_excel=self.chk_ocr_excel.isChecked(), pdf_path=pdf_path,
                output_zip=output_zip, subir_servidor=subir_srv,
                server_url=srv_url, username=srv_user,
                password=srv_pass,
                deepseek_api_key=self.input_deepseek_key.text().strip() or None,
                modo_escaneo=str(self.combo_modo_escaneo.currentData() or ESCANEO_MODO_DEFAULT),
                enderezar_guia=self.chk_enderezar_guia.isChecked(),
                intensidad_escaneo=self.slider_intensidad_escaneo.value(),
            )
            self.worker.log_signal.connect(self.agregar_log)
            self.worker.progress_signal.connect(self.progress_bar.setValue)
            self.worker.finished_signal.connect(self.proceso_completado)
            self.worker.error_signal.connect(self.proceso_error)
            self.worker.start()

        def closeEvent(self, event):
            if self.worker is not None and self.worker.isRunning():
                resp = QMessageBox.question(
                    self, "Proceso en ejecución",
                    "Hay un procesamiento activo. ¿Deseas cancelarlo y cerrar la ventana?",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if resp != QMessageBox.Yes:
                    event.ignore()
                    return
                self.worker.cancelar()
                self.btn_procesar.setEnabled(False)
                self.worker.wait()
            self._guardar_api_key_auto(forzar=True)
            self._guardar_url_auto()
            event.accept()

        def proceso_completado(self, res: dict):
            self.btn_procesar.setEnabled(True)
            extra_scan = (
                f"\n• Facturas Excel mejoradas (CamScanner): {res['fotos_escaneadas']}"
                if res.get("fotos_escaneadas", 0) > 0
                else ""
            )
            extra = "\n\n🚀 ¡Además fue subido e importado automáticamente en el servidor!" if res.get("subido_servidor") else ""
            QMessageBox.information(
                self, "Proceso Completado",
                f"Paquete generado con éxito:\n{res['zip_path']}\n\n"
                f"• Facturas procesadas: {res['facturas']}\n"
                f"• Artículos extraídos: {res['articulos']}\n"
                f"• Facturas con Notas: {res.get('notas', 0)}\n"
                f"• Imágenes empaquetadas: {res['imagenes']}\n"
                f"• Fotos huérfanas: {res['huerfanas']}{extra_scan}{extra}",
            )

        def proceso_error(self, mensaje: str):
            self.btn_procesar.setEnabled(True)
            self.agregar_log(f"<br><span style='color:#f87171;'><b>❌ ERROR: {html.escape(mensaje)}</b></span>")
            QMessageBox.critical(self, "Error en el procesamiento", mensaje)


if __name__ == "__main__":
    if not _HAS_PYSIDE6:
        print("Error: PySide6 es requerido para ejecutar la interfaz gráfica.", file=sys.stderr)
        sys.exit(1)
    app = QApplication(sys.argv)
    ventana = VentanaProcesadorLocal()
    ventana.show()
    sys.exit(app.exec())
