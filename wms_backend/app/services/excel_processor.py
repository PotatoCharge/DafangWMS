"""
excel_processor.py — Procesador robusto e infalible de manifiestos China → BD (Servidor).

Incluye:
1. OCR Excel: Motor 3:00 PM intacto (7 variantes + 3 PSMs + LANCZOS 1800px + Voto por Consenso).
2. PDF -> JPG Ligero + OCR Rápido: Convierte primero todo el PDF a fotos .JPG (~100KB) y ejecuta
   OCR con rescate y auto-enderezado a 180°.
3. Rescate Estricto en Excel: Si tras el PDF una factura queda sin foto, revisa ÚNICAMENTE las
   filas propias de esa factura (b_ini <= frow <= b_fin) y solo asigna si el OCR confirma el número.
4. Blindaje de Cliente por Bloque, Pesos (Unitario/Total), CBM y Notas automáticas.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import io
import logging
import os
import re
import shutil
import threading
import time
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Optional
from uuid import uuid4

import pymupdf  # PyMuPDF
import openpyxl
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import Cliente, Contenedor, FacturaInventario, ItemFactura

try:
    from app.models import FotoComprobanteHuerfana
    _HUERFANAS_MODEL_OK = True
except ImportError:
    _HUERFANAS_MODEL_OK = False

# ═══════════════════════════════════════════════════════════════════
#  CONFIGURACIÓN
# ═══════════════════════════════════════════════════════════════════
MAX_FILE_BYTES = 1000 * 1024 * 1024
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_ROWS = 20_000
TRANSLATE_MAX_RETRIES = 2
XLSX_MAGIC = b"PK\x03\x04"
ALLOWED_EXTENSIONS = {".xlsx", ".xlsm"}
SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9 _\-]")
CBM_MIN, CBM_MAX = 0.001, 35.0

try:
    import argostranslate.package
    import argostranslate.translate
    _ARGOS_AVAILABLE = True
except ImportError:
    _ARGOS_AVAILABLE = False

try:
    from deep_translator import MyMemoryTranslator  # type: ignore
    _MYMEMORY_AVAILABLE = True
except ImportError:
    _MYMEMORY_AVAILABLE = False

try:
    import pytesseract  # type: ignore
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps  # type: ignore
    _HAS_PYTESSERACT = True
    _HAS_IMAGEFILTER = True
except ImportError:
    _HAS_PYTESSERACT = False
    _HAS_IMAGEFILTER = False

_TESSERACT_BIN = shutil.which("tesseract")
_OCR_AVAILABLE = bool(_TESSERACT_BIN and _HAS_PYTESSERACT)
_ARGOS_LOCK = threading.Lock()

logger = logging.getLogger("excel_processor")
if not logger.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [row=%(row)s] %(message)s"))
    logger.addHandler(_h)
    logger.setLevel(logging.INFO)


# ═══════════════════════════════════════════════════════════════════
#  UTILIDADES PURAS Y DETECTORES ESTRUCTURALES
# ═══════════════════════════════════════════════════════════════════
def parse_float(value: Any) -> float:
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip().replace(",", "."))
        except (ValueError, AttributeError):
            return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def parse_int_qty(value: Any) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value) if value > 0 else None
    if isinstance(value, str):
        s = value.strip()
        if s.replace(".", "", 1).isdigit():
            v = int(float(s))
            return v if v > 0 else None
    return None


def _es_cbm(v: Any, permitir_entero: bool = False) -> Optional[float]:
    if v is None:
        return None
    try:
        n = float(str(v).strip().replace(",", "."))
    except (ValueError, TypeError):
        return None
    if CBM_MIN <= n <= CBM_MAX:
        if permitir_entero or n != int(n):
            return round(n, 4)
    return None


def detectar_cbm(row: tuple, col_cbm_dinamica: Optional[int] = None) -> float:
    if col_cbm_dinamica is not None and 0 <= col_cbm_dinamica < len(row):
        if col_cbm_dinamica + 1 < len(row):
            val_cobrado = _es_cbm(row[col_cbm_dinamica + 1], permitir_entero=True)
            if val_cobrado is not None:
                return round(val_cobrado, 4)
        val_exacto = _es_cbm(row[col_cbm_dinamica], permitir_entero=True)
        if val_exacto is not None:
            return round(val_exacto, 4)

    cols = range(len(row) - 1, max(3, len(row) - 12), -1)
    for c_idx in cols:
        if c_idx < len(row) and c_idx - 1 >= 0:
            n1 = _es_cbm(row[c_idx], permitir_entero=True)
            n2 = _es_cbm(row[c_idx - 1], permitir_entero=True)
            if n1 is not None and n1 == n2:
                return round(n1, 4)
    for c_idx in cols:
        if c_idx < len(row):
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


def detectar_medida(row: tuple, cols=None) -> Optional[str]:
    med, _ = detectar_medida_con_col(row, cols)
    return med


def _es_peso_valido(v: Any) -> Optional[float]:
    if v is None:
        return None
    if isinstance(v, str):
        s = v.strip()
        if not s or "*" in s or "×" in s or re.search(r"\d{2,4}[./-]\d{1,2}", s):
            return None
    n = parse_float(v)
    if 0.05 <= n <= 50_000.0:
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
    if val is None:
        return None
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


def detectar_inv_no(row: tuple, col_inv_dinamica: Optional[int] = None) -> tuple[Optional[str], Optional[int]]:
    cols_a_revisar = []
    if col_inv_dinamica is not None:
        cols_a_revisar.extend([col_inv_dinamica, col_inv_dinamica - 1, col_inv_dinamica + 1])
    for c in (18, 17, 16, 15, 14):
        if c not in cols_a_revisar:
            cols_a_revisar.append(c)

    for col_idx in cols_a_revisar:
        if 0 <= col_idx < len(row) and row[col_idx] is not None:
            clean = limpiar_numero_factura(row[col_idx])
            if clean:
                return clean, col_idx
    return None, None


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


def sanitize_folder_name(raw: Any, fallback: str = "sin_nombre") -> str:
    if raw is None:
        return fallback
    cleaned = SAFE_NAME_RE.sub("", str(raw)).strip()
    return cleaned or fallback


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
#  TRADUCCIÓN (Diccionario Local → Argos Translate → MyMemory)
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


class Translator:
    def __init__(self):
        self._argos_ready = False
        if _ARGOS_AVAILABLE:
            try:
                instalados = argostranslate.package.get_installed_packages()
                pares = {(p.from_code, p.to_code) for p in instalados}
                self._argos_ready = (("zh", "es") in pares) or (("zh", "en") in pares and ("en", "es") in pares)
            except Exception:
                self._argos_ready = False

    @lru_cache(maxsize=20_000)
    def translate(self, text: str) -> str:
        if not text or not text.strip():
            return text or ""
        src = " ".join(text.replace("\n", " ").split()).strip()

        if src in DICCIONARIO_CHINO_ES:
            return DICCIONARIO_CHINO_ES[src]

        for chino, esp in sorted(DICCIONARIO_CHINO_ES.items(), key=lambda x: len(x[0]), reverse=True):
            if chino in src:
                resto = src.replace(chino, "").strip()
                if not resto or all(not ("\u4e00" <= ch <= "\u9fff") for ch in resto):
                    return f"{esp} {resto}".strip()
                if resto in DICCIONARIO_CHINO_ES:
                    return f"{esp} ({DICCIONARIO_CHINO_ES[resto]})"

        if _ARGOS_AVAILABLE and self._argos_ready:
            try:
                with _ARGOS_LOCK:
                    result = argostranslate.translate.translate(src, "zh", "es")
                if self._valido(result, src):
                    return result.strip()
            except Exception:
                pass

        if _MYMEMORY_AVAILABLE:
            for intento in range(TRANSLATE_MAX_RETRIES):
                try:
                    mm_client = MyMemoryTranslator(source="zh-CN", target="es-ES", email="logistica@wms.com")
                    result = mm_client.translate(src)
                    if self._valido(result, src):
                        return result.strip()
                except Exception:
                    time.sleep(0.15 * (intento + 1))
                    continue

        return src

    @staticmethod
    def _valido(t: str, original: str) -> bool:
        if not t or not isinstance(t, str):
            return False
        s = t.strip()
        if not s or s == original.strip():
            return False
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

    if col_desc > 2 and len(row) > 2 and row[2] is not None:
        val_2 = str(row[2]).strip()
        if val_2 and val_2.lower() != "nan":
            es_tel = bool(re.search(r"0\d{3}[-\s]?\d{7,8}", val_2))
            es_fecha = bool(re.search(r"\d{2,4}[./-]\d{1,2}[./-]\d{1,2}日?", val_2))
            es_serial = bool(detectar_serial_contenedor((val_2,)))
            if not es_tel and not es_fecha and not es_serial:
                if es_texto_nota_operativa(val_2) or (not es_fila_cierre and re.match(r"^[A-Za-zÁÉÍÓÚÑáéíóúñ\s]{3,25}$", val_2)):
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
#  IMÁGENES Y ZIPFILE (Soporta multi-imagen por celda y WPS DISPIMG)
# ═══════════════════════════════════════════════════════════════════
class ImageIndex:
    def __init__(self, file_content: bytes):
        self.by_cell: dict[int, dict[int, list[str]]] = {}
        self.by_dispimg_id: dict[str, str] = {}
        self._saved_by_hash: dict[str, str] = {}
        self._file_bytes = file_content
        self._parse()

    def _parse(self):
        import xml.etree.ElementTree as ET
        try:
            with zipfile.ZipFile(io.BytesIO(self._file_bytes)) as z:
                namelist = set(z.namelist())
                drawings = [n for n in namelist if n.startswith("xl/drawings/drawing") and n.endswith(".xml")]
                for d in drawings:
                    rel_name = d.replace("xl/drawings/", "xl/drawings/_rels/") + ".rels"
                    if rel_name not in namelist:
                        continue
                    rels = self._parse_rels(z.read(rel_name))
                    self._parse_drawing(z.read(d), rels)

                if "xl/cellimages.xml" in namelist and "xl/_rels/cellimages.xml.rels" in namelist:
                    rels_ci = {}
                    for rel in ET.fromstring(z.read("xl/_rels/cellimages.xml.rels")):
                        r_id, target = rel.attrib.get("Id"), rel.attrib.get("Target", "")
                        if r_id and target:
                            clean_t = target.lstrip("/")
                            if not clean_t.startswith("xl/"):
                                clean_t = "xl/" + clean_t.replace("../", "")
                            rels_ci[r_id] = clean_t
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
        except Exception as e:
            logger.warning("Error indexando imágenes: %s", e, extra={"row": "-"})

    @staticmethod
    def _parse_rels(xml_bytes: bytes) -> dict[str, str]:
        import xml.etree.ElementTree as ET
        result = {}
        try:
            for rel in ET.fromstring(xml_bytes):
                r_id, target = rel.attrib.get("Id"), rel.attrib.get("Target", "")
                if r_id and target:
                    result[r_id] = target.replace("../", "xl/")
        except Exception:
            pass
        return result

    def _parse_drawing(self, xml_bytes: bytes, rels: dict[str, str]):
        import xml.etree.ElementTree as ET
        ns = {
            "xdr": "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
            "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
        }
        try:
            for anchor in list(ET.fromstring(xml_bytes)):
                frm, blip = anchor.find("xdr:from", ns), anchor.find(".//a:blip", ns)
                if frm is None or blip is None:
                    continue
                row_el, col_el = frm.find("xdr:row", ns), frm.find("xdr:col", ns)
                if row_el is None or col_el is None:
                    continue
                r_id = blip.attrib.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed")
                if r_id and r_id in rels:
                    lista_celda = self.by_cell.setdefault(int(row_el.text), {}).setdefault(int(col_el.text), [])
                    if rels[r_id] not in lista_celda:
                        lista_celda.append(rels[r_id])
        except Exception:
            pass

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
    ) -> Optional[str]:
        if usadas is None:
            usadas = set()
        for r_idx in [row_idx, row_idx - 1, row_idx - 2, row_idx - 3]:
            if r_idx < bloque_inicio or r_idx not in self.by_cell:
                continue
            for c_idx in col_range:
                for media in self.by_cell[r_idx].get(c_idx, []):
                    if media and media not in usadas:
                        return media
        for c_idx in col_range:
            if c_idx < len(row_tuple) and row_tuple[c_idx] is not None:
                m = re.search(r'DISPIMG\(\s*"([^"]+)"', str(row_tuple[c_idx]))
                if m:
                    media = self.by_dispimg_id.get(m.group(1))
                    if media and media not in usadas:
                        return media
        return None

    def guardar(self, media_name: Optional[str], prefijo: str, cliente: Any, factura: Any) -> Optional[str]:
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
        return self.guardar_bytes(data, prefijo, cliente, factura, ext)

    def guardar_bytes(self, data: bytes, prefijo: str, cliente: Any, factura: Any, ext: str = ".jpg") -> Optional[str]:
        h = hashlib.md5(data).hexdigest()[:12]
        if h in self._saved_by_hash:
            return self._saved_by_hash[h]

        base_path = os.path.join(
            "static", "images", sanitize_folder_name(cliente, "cliente"), sanitize_folder_name(factura, "factura")
        )
        os.makedirs(base_path, exist_ok=True)
        ruta_fisica = os.path.join(base_path, f"{sanitize_folder_name(prefijo, 'IMG')}_{h}{ext}")
        try:
            with open(ruta_fisica, "wb") as f:
                f.write(data)
        except OSError:
            return None

        ruta_final = ruta_fisica.replace("\\", "/")
        self._saved_by_hash[h] = ruta_final
        return ruta_final


# ═══════════════════════════════════════════════════════════════════
#  CLASES DE RESULTADOS Y DB HELPERS
# ═══════════════════════════════════════════════════════════════════
@dataclass
class RowError:
    row: int
    message: str


@dataclass
class ProcessResult:
    mensaje: str
    n_interno_contenedor: str
    clientes_creados: int = 0
    facturas_procesadas: int = 0
    articulos_procesados: int = 0
    filas_leidas: int = 0
    duplicados_saltados: int = 0
    errores: list[RowError] = field(default_factory=list)
    warnings: list[RowError] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "mensaje": self.mensaje,
            "n_interno_contenedor": self.n_interno_contenedor,
            "clientes_creados": self.clientes_creados,
            "facturas_procesadas": self.facturas_procesadas,
            "articulos_procesados": self.articulos_procesados,
            "filas_leidas": self.filas_leidas,
            "duplicados_saltados": self.duplicados_saltados,
            "errores": [{"fila": e.row, "mensaje": e.message} for e in self.errores],
            "warnings": [{"fila": e.row, "mensaje": e.message} for e in self.warnings],
        }


def get_or_create_contenedor(db: Session, numero_interno: str) -> Contenedor:
    numero_interno = numero_interno.strip().upper()
    obj = db.query(Contenedor).filter(Contenedor.numero_interno == numero_interno).first()
    if obj:
        return obj
    obj = Contenedor(numero_interno=numero_interno)
    db.add(obj)
    db.flush()
    return obj


def get_or_create_cliente(db: Session, codigo: str, nombre: str, telefonos: Optional[str], stats: ProcessResult) -> Cliente:
    obj = db.query(Cliente).filter(Cliente.codigo_cliente == codigo).first()
    if obj:
        if telefonos:
            existentes = set((obj.telefono or "").split(" / ")) - {""}
            nuevos = set(telefonos.split(" / "))
            merged = " / ".join(sorted(existentes | nuevos))
            if merged and merged != (obj.telefono or ""):
                obj.telefono = merged
        return obj
    obj = Cliente(codigo_cliente=codigo, nombre=nombre, telefono=telefonos)
    db.add(obj)
    db.flush()
    stats.clientes_creados += 1
    return obj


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
        img = Image.open(io.BytesIO(image_bytes))
        if img.width < 1800:
            ratio = 1800 / img.width
            img = img.resize((1800, int(img.height * ratio)), Image.Resampling.LANCZOS)

        variantes = _generar_variantes(img)
        whitelist_estricto = "-c tessedit_char_whitelist=0123456789No.NÜº"
        psms = ("--psm 6", "--psm 7", "--psm 11")

        textos = []
        for _nombre, v in variantes:
            for psm in psms:
                try:
                    t = pytesseract.image_to_string(v, config=f"{psm} {whitelist_estricto}", timeout=3)
                    if t and t.strip():
                        textos.append(t)
                except Exception:
                    continue
        return textos
    except Exception:
        return []


def leer_numero_ocr_detallado(image_bytes: bytes, cierres_esperados: Optional[list[str]] = None) -> tuple[Optional[str], Optional[str], str]:
    if not _OCR_AVAILABLE:
        return None, None, "SIN_OCR"
    try:
        textos = _obtener_texto_ocr(image_bytes)
        if not textos:
            return None, None, "ILEGIBLE"

        votos: Counter = Counter()
        for t in textos:
            for pat in (r"No\.?\s*(\d{3,8})", r"N[°º]\.?\s*(\d{3,8})", r"N[o0]\s*[.:]?\s*(\d{3,8})"):
                for m in re.finditer(pat, t, re.IGNORECASE):
                    raw = m.group(1)
                    for candidato in (raw, raw.lstrip("0") or "0"):
                        if 3 <= len(candidato) <= 8:
                            votos[candidato] += 5
            for m in re.finditer(r"(?<!\d)(\d{3,8})(?!\d)", t):
                raw = m.group(1)
                for candidato in (raw, raw.lstrip("0") or "0"):
                    if 3 <= len(candidato) <= 8:
                        votos[candidato] += 1

        if not votos:
            return None, None, "ILEGIBLE"

        ordenados = votos.most_common()
        mejor_crudo = ordenados[0][0]

        if cierres_esperados:
            esperados = set(cierres_esperados)
            for num, _v in ordenados:
                if num in esperados:
                    return num, num, "EXACTO"
            for num, _v in ordenados:
                mejor, mejor_dist = None, 99
                for esp in esperados:
                    if abs(len(esp) - len(num)) > 1:
                        continue
                    d = _levenshtein(num, esp)
                    if d < mejor_dist:
                        mejor_dist, mejor = d, esp
                if mejor and mejor_dist <= 1:
                    return mejor, num, f"CORREGIDO ({num}➔{mejor})"
            return None, mejor_crudo, "SIN_COINCIDENCIA"

        return mejor_crudo, mejor_crudo, "LIBRE"
    except Exception:
        return None, None, "ERROR"


def leer_numero_ocr(image_bytes: bytes, cierres_esperados: Optional[list[str]] = None) -> Optional[str]:
    num, _, _ = leer_numero_ocr_detallado(image_bytes, cierres_esperados)
    return num


def _procesar_una_foto(file_bytes: bytes, media: str, frow: int, cierres_esperados: list[str]) -> tuple:
    try:
        with zipfile.ZipFile(io.BytesIO(file_bytes)) as z:
            if media not in z.namelist():
                return media, frow, None
            data_img = z.read(media)
    except Exception:
        return media, frow, None
    num = leer_numero_ocr(data_img, cierres_esperados=cierres_esperados)
    return media, frow, num


def asociar_fotos_facturas_por_ocr(cierres, fotos, img_index):
    asignadas: dict = {}
    huerfanas: list = []
    if not fotos:
        return asignadas, huerfanas

    inv_por_num = {inv: crow for crow, inv in cierres}
    cierres_esperados = list(inv_por_num.keys())
    ocr_hits = 0

    resultados_ocr = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(_procesar_una_foto, img_index._file_bytes, media, frow, cierres_esperados)
            for frow, media in fotos
        ]
        for future in concurrent.futures.as_completed(futures):
            resultados_ocr.append(future.result())

    fotos_no_asignadas = []
    for media, frow, num in resultados_ocr:
        if num and num in inv_por_num and num not in asignadas:
            asignadas[num] = (media, frow)
            ocr_hits += 1
        else:
            fotos_no_asignadas.append((media, frow, num))

    facturas_sin_foto = [num for num in cierres_esperados if num not in asignadas]
    tasa_ocr = ocr_hits / max(1, len(fotos))
    if facturas_sin_foto and fotos_no_asignadas and tasa_ocr < 0.5:
        libres = sorted(fotos_no_asignadas, key=lambda x: x[1])
        libres_usadas = set()
        for num in facturas_sin_foto:
            crow = inv_por_num[num]
            mejor_idx, mejor_dist = None, 10**9
            for i, (media, frow, _n) in enumerate(libres):
                if i in libres_usadas:
                    continue
                dist = abs(frow - crow)
                if dist < mejor_dist:
                    mejor_dist, mejor_idx = dist, i
            if mejor_idx is not None and mejor_dist <= 30:
                media, frow, _n = libres[mejor_idx]
                asignadas[num] = (media, frow)
                libres_usadas.add(mejor_idx)
        huerfanas = [(m, r, n) for i, (m, r, n) in enumerate(libres) if i not in libres_usadas]
    else:
        huerfanas = fotos_no_asignadas

    return asignadas, huerfanas


# ═══════════════════════════════════════════════════════════════════
#  2. CONVERSIÓN PDF -> JPG LIGERO + OCR VELOZ CON RESCATE 180°
# ═══════════════════════════════════════════════════════════════════
NUMEROS_PLANTILLA_IGNORAR = {
    "5713000", "0517253", "517253", "5113285",
    "18022948", "18675066", "13326829", "41457130", "41205172",
}


def _comprimir_pixmap_a_jpg_ligero(raw_png_bytes: bytes, max_width: int = 1400, quality: int = 75) -> bytes:
    img = Image.open(io.BytesIO(raw_png_bytes)).convert("RGB")
    if img.width > max_width:
        ratio = max_width / img.width
        img = img.resize((max_width, int(img.height * ratio)), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=quality, optimize=True)
    return out.getvalue()


def convertir_pdf_bytes_a_lista_jpg(pdf_bytes: bytes) -> list[tuple[int, bytes]]:
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    raw_pages = [(i, doc[i].get_pixmap(dpi=150).tobytes("png")) for i in range(len(doc))]
    doc.close()

    paginas_jpg: list[tuple[int, bytes]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        futs = {executor.submit(_comprimir_pixmap_a_jpg_ligero, raw_b): idx for idx, raw_b in raw_pages}
        for fut in concurrent.futures.as_completed(futs):
            idx = futs[fut]
            paginas_jpg.append((idx, fut.result()))

    paginas_jpg.sort(key=lambda x: x[0])
    return paginas_jpg


def _votar_texto_pdf(t: str, votos: Counter):
    if not t:
        return
    for pat in (r"No\.?\s*(\d{3,8})", r"N[°º]\.?\s*(\d{3,8})", r"N[o0]\s*[.:]?\s*(\d{3,8})"):
        for m in re.finditer(pat, t, re.IGNORECASE):
            raw = m.group(1)
            for candidato in (raw, raw.lstrip("0") or "0"):
                if 3 <= len(candidato) <= 8 and candidato not in NUMEROS_PLANTILLA_IGNORAR:
                    votos[candidato] += 5
    for m in re.finditer(r"(?<!\d)(\d{3,8})(?!\d)", t):
        raw = m.group(1)
        if raw in NUMEROS_PLANTILLA_IGNORAR:
            continue
        for candidato in (raw, raw.lstrip("0") or "0"):
            if 3 <= len(candidato) <= 8 and candidato not in NUMEROS_PLANTILLA_IGNORAR:
                votos[candidato] += 1


def _buscar_match_en_votos(votos: Counter, esperados: set[str]) -> tuple[Optional[str], Optional[str], Optional[str]]:
    if not votos or not esperados:
        return None, None, None
    ordenados = votos.most_common()
    for num, _pts in ordenados:
        if num in esperados:
            return num, num, "EXACTO"
    for num, pts in ordenados:
        if pts < 2:
            continue
        mejor, mejor_dist = None, 99
        for esp in esperados:
            if abs(len(esp) - len(num)) > 1:
                continue
            d = _levenshtein(num, esp)
            if d < mejor_dist:
                mejor_dist, mejor = d, esp
        if mejor and mejor_dist <= 1:
            return mejor, num, f"CORREGIDO ({num}➔{mejor})"
    return None, None, None


def leer_numero_ocr_pdf(
    jpg_bytes: bytes, cierres_esperados: Optional[list[str]] = None,
) -> tuple[Optional[str], Optional[str], str]:
    if not _OCR_AVAILABLE:
        return None, None, "SIN_OCR"
    try:
        img = Image.open(io.BytesIO(jpg_bytes))
        if img.width < 1800:
            ratio = 1800 / img.width
            img = img.resize((1800, int(img.height * ratio)), Image.Resampling.LANCZOS)

        w, h = img.size
        whitelist = "-c tessedit_char_whitelist=0123456789No.NÜº"
        esperados = set(cierres_esperados) if cierres_esperados else set()

        def _evaluar_encabezado(img_base) -> Counter:
            votos_local: Counter = Counter()
            crop_top = img_base.crop((int(w * 0.35), 0, w, int(h * 0.22)))
            gray = crop_top.convert("L")
            gray_auto = ImageOps.autocontrast(gray, cutoff=2)
            high = ImageEnhance.Contrast(gray_auto).enhance(2.8)
            bw = gray_auto.point(lambda p: 255 if p > 140 else 0, mode="1").convert("L")
            sharp = crop_top.filter(ImageFilter.SHARPEN).filter(ImageFilter.SHARPEN) if _HAS_IMAGEFILTER else crop_top

            for v in (gray_auto, high, bw, sharp):
                for psm in ("--psm 6", "--psm 7"):
                    try:
                        t = pytesseract.image_to_string(v, config=f"{psm} {whitelist}", timeout=2)
                        _votar_texto_pdf(t, votos_local)
                        if esperados and votos_local:
                            top_cand, top_pts = votos_local.most_common(1)[0]
                            if top_cand in esperados and top_pts >= 10:
                                return votos_local
                    except Exception:
                        continue

            crop_wide = img_base.crop((int(w * 0.20), 0, w, int(h * 0.32))).convert("L")
            wide_auto = ImageOps.autocontrast(crop_wide, cutoff=2)
            inv = ImageOps.invert(gray_auto)
            for v in (wide_auto, inv):
                for psm in ("--psm 6", "--psm 11"):
                    try:
                        t = pytesseract.image_to_string(v, config=f"{psm} {whitelist}", timeout=2)
                        _votar_texto_pdf(t, votos_local)
                    except Exception:
                        continue
            return votos_local

        votos = _evaluar_encabezado(img)
        if esperados:
            num_m, crudo_m, met_m = _buscar_match_en_votos(votos, esperados)
            if num_m:
                return num_m, crudo_m, met_m

        max_pts_arriba = votos.most_common(1)[0][1] if votos else 0
        votos_180: Counter = Counter()
        if max_pts_arriba < 10:
            votos_180 = _evaluar_encabezado(img.rotate(180))
            if esperados:
                num_180, crudo_180, met_180 = _buscar_match_en_votos(votos_180, esperados)
                if num_180:
                    return num_180, crudo_180, f"{met_180} (Rotada 180°)"

        votos_totales = votos + votos_180
        if not votos_totales:
            return None, None, "ILEGIBLE"
        mejor_crudo = votos_totales.most_common(1)[0][0]
        return (None, mejor_crudo, "SIN_COINCIDENCIA") if esperados else (mejor_crudo, mejor_crudo, "LIBRE")
    except Exception:
        return None, None, "ERROR"


def _rotar_bytes_180(image_bytes: bytes) -> bytes:
    try:
        img = Image.open(io.BytesIO(image_bytes)).rotate(180, expand=True)
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=75, optimize=True)
        return out.getvalue()
    except Exception:
        return image_bytes


# ═══════════════════════════════════════════════════════════════════
#  ENTRY POINT PRINCIPAL
# ═══════════════════════════════════════════════════════════════════
def procesar_excel_china(
    file_content: bytes,
    filename: str,
    db: Session,
    col_desc: int,
    col_qty: int,
    contenedor_manual: str,
    procesar_fotos_comprobantes: bool = True,
    pdf_content: bytes = None,
) -> dict:
    validate_file(file_content, filename)
    file_hash = content_hash(file_content)

    contenedor_actual = get_or_create_contenedor(db, contenedor_manual)

    if hasattr(FacturaInventario, "import_hash"):
        ya_importado = db.query(FacturaInventario).filter(
            FacturaInventario.import_hash == file_hash,
            FacturaInventario.contenedor_id == contenedor_actual.id,
        ).first()
        if ya_importado:
            return ProcessResult("Archivo ya importado previamente en ESTE contenedor.", contenedor_manual).as_dict()

    try:
        wb = openpyxl.load_workbook(io.BytesIO(file_content), read_only=True, data_only=True)
    except Exception as e:
        raise ValueError(f"No se pudo abrir el Excel: {e}")
    ws = wb.active
    img_index = ImageIndex(file_content)
    todas_filas = list(ws.iter_rows(values_only=True))

    col_desc_dinamica = col_qty_dinamica = col_peso_unit_dinamica = col_peso_total_dinamica = col_cbm_dinamica = col_inv_dinamica = None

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

    conteo_inv = {}
    for row in todas_filas:
        for c_idx in range(len(row) - 1, max(0, len(row) - 10), -1):
            if limpiar_numero_factura(row[c_idx]):
                conteo_inv[c_idx] = conteo_inv.get(c_idx, 0) + 1
    if conteo_inv:
        col_inv_dinamica = max(conteo_inv, key=conteo_inv.get)

    if col_desc_dinamica is None or col_qty_dinamica is None:
        conteo_chinos, conteo_numeros, conteo_cierres_qty = {}, {}, {}
        for row in todas_filas[:250]:
            inv_test, _ = detectar_inv_no(row, col_inv_dinamica)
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
    if col_cbm_dinamica is None and col_inv_dinamica is not None and col_inv_dinamica >= 10:
        col_cbm_dinamica = col_inv_dinamica - 4

    cierres_globales = []
    textos_unicos_a_traducir = set()

    for r_idx, row in enumerate(todas_filas):
        if r_idx > MAX_ROWS:
            break
        if es_fila_cabecera_tabla(row) or es_fila_resumen_contenedor(row):
            continue
        inv, _ = detectar_inv_no(row, col_inv_dinamica)
        if inv:
            cierres_globales.append((r_idx, inv))
        if len(row) > col_desc and row[col_desc]:
            txt = " ".join(str(row[col_desc]).replace("\n", " ").split()).strip()
            if txt and any("\u4e00" <= ch <= "\u9fff" for ch in txt):
                textos_unicos_a_traducir.add(txt)

    translator = Translator()
    diccionario_traducciones = {}
    if textos_unicos_a_traducir:
        def _traducir_worker(t):
            return t, translator.translate(t)

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
            futures_trans = [executor.submit(_traducir_worker, t) for t in textos_unicos_a_traducir]
            for f in concurrent.futures.as_completed(futures_trans):
                try:
                    t_orig, t_trad = f.result()
                    diccionario_traducciones[t_orig] = t_trad
                except Exception:
                    pass

    min_col_fotos = max(10, col_inv_dinamica - 2) if col_inv_dinamica else 14
    foto_por_factura = {}
    fotos_huerfanas = []
    if procesar_fotos_comprobantes:
        fotos_comprobante = img_index.fotos_comprobante(min_col=min_col_fotos)
        foto_por_factura_ocr, fotos_huerfanas = asociar_fotos_facturas_por_ocr(cierres_globales, fotos_comprobante, img_index)
        foto_por_factura = {inv: m for inv, (m, _row) in foto_por_factura_ocr.items()}

    contenedor_actual = get_or_create_contenedor(db, contenedor_manual)
    result = ProcessResult("Archivo procesado con éxito", contenedor_actual.numero_interno)
    cliente_codigo, cliente_nombre = "DESCONOCIDO", "Cliente Desconocido"
    cliente_telefonos = set()
    current_items, notas_bloque = [], []
    bloque_inicio = 0
    fotos_usadas_bloque = set()
    cliente_fijado_en_bloque = False
    rangos_filas_por_factura: dict[str, list[tuple[int, int]]] = {}

    try:
        for row_idx, row in enumerate(todas_filas):
            if row_idx > MAX_ROWS:
                break
            result.filas_leidas += 1

            try:
                serial_cand = detectar_serial_contenedor(row)
                if serial_cand and not contenedor_actual.serial:
                    contenedor_actual.serial = serial_cand

                if es_fila_cabecera_tabla(row) or es_fila_resumen_contenedor(row):
                    continue

                val_0 = str(row[0]).strip() if len(row) > 0 and row[0] is not None else ""
                val_1 = str(row[1]).strip() if len(row) > 1 and row[1] is not None else ""

                desc_raw = str(row[col_desc]).strip() if len(row) > col_desc and row[col_desc] is not None else None
                desc_original = " ".join(desc_raw.replace("\n", " ").split()).strip() if desc_raw else None
                if desc_original and desc_original.lower() == "nan":
                    desc_original = None

                qty = parse_int_qty(row[col_qty]) if len(row) > col_qty else None
                medida, col_medida_idx = detectar_medida_con_col(row)
                inv_no, inv_col = detectar_inv_no(row, col_inv_dinamica)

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

                if inv_no is not None and qty and (desc_original or medida) and not es_fila_trampa(desc_original or ""):
                    if medida or not _parece_referencia(desc_original or ""):
                        foto_media = img_index.buscar_en_bloque(row_idx, bloque_inicio, row, range(4), fotos_usadas_bloque)
                        if foto_media:
                            fotos_usadas_bloque.add(foto_media)
                        texto_guardar = desc_original or "Sin descripción"
                        peso_u, peso_t = detectar_pesos_item(
                            row, qty, col_peso_unit_dinamica, col_peso_total_dinamica, col_medida_idx, col_qty
                        )
                        current_items.append({
                            "descripcion_original": texto_guardar,
                            "descripcion_traducida": diccionario_traducciones.get(texto_guardar, texto_guardar),
                            "cantidad": qty, "medida": medida,
                            "cbm": detectar_cbm(row, col_cbm_dinamica),
                            "peso_unitario": peso_u, "peso_total": peso_t, "foto_media": foto_media,
                        })
                        es_cierre_en_fila_item = True

                if inv_no is None:
                    if qty and not es_fila_trampa(desc_original or ""):
                        texto_orig = (desc_original or "").strip()

                        if not texto_orig and not medida and current_items:
                            inv_no = f"S/N-{uuid4().hex[:5].upper()}"
                            inv_col = col_inv_dinamica or 16
                            es_cierre_fantasma = True
                        elif medida or not _parece_referencia(desc_original or ""):
                            foto_media = img_index.buscar_en_bloque(row_idx, bloque_inicio, row, range(4), fotos_usadas_bloque)
                            if foto_media:
                                fotos_usadas_bloque.add(foto_media)
                            texto_guardar = desc_original or "Sin descripción"
                            peso_u, peso_t = detectar_pesos_item(
                                row, qty, col_peso_unit_dinamica, col_peso_total_dinamica, col_medida_idx, col_qty
                            )
                            current_items.append({
                                "descripcion_original": texto_guardar,
                                "descripcion_traducida": diccionario_traducciones.get(texto_guardar, texto_guardar),
                                "cantidad": qty, "medida": medida,
                                "cbm": detectar_cbm(row, col_cbm_dinamica),
                                "peso_unitario": peso_u, "peso_total": peso_t, "foto_media": foto_media,
                            })

                    if not es_cierre_fantasma:
                        continue

                rangos_filas_por_factura.setdefault(inv_no, []).append((bloque_inicio, row_idx))

                cliente_db = get_or_create_cliente(
                    db, cliente_codigo, cliente_nombre, " / ".join(sorted(cliente_telefonos)) or None, result
                )
                monto_bloque = parse_float(row[inv_col - 1]) if inv_col and inv_col > 0 else 0.0
                cbm_row = detectar_cbm(row, col_cbm_dinamica)
                if es_cierre_en_fila_item and len(current_items) > 1:
                    cbm_row = round(sum(it["cbm"] for it in current_items), 4)

                ruta_foto_inv = img_index.guardar(foto_por_factura.get(inv_no), f"INV_{inv_no}", cliente_codigo, inv_no)
                factura_ex = db.query(FacturaInventario).filter(
                    FacturaInventario.numero_factura == inv_no,
                    FacturaInventario.contenedor_id == contenedor_actual.id,
                ).first()

                total_cant = sum(it["cantidad"] for it in current_items)

                notas_traducidas = []
                for n_raw in notas_bloque:
                    n_es = traducir_nota_logistica(n_raw, translator)
                    if n_es and n_es not in notas_traducidas:
                        notas_traducidas.append(n_es)
                nota_final_str = " | ".join(notas_traducidas) if notas_traducidas else None

                if not current_items:
                    result.warnings.append(RowError(
                        row_idx,
                        f"Factura {inv_no} detectada SIN ítems previos en su bloque. "
                        f"Se creó vacía — revisa manualmente si le faltan ítems.",
                    ))

                if factura_ex:
                    if current_items and _huella_items(current_items) == _huella_items_db(factura_ex.items):
                        result.duplicados_saltados += 1
                    else:
                        factura_ex.cantidad_esperada = (factura_ex.cantidad_esperada or 0) + total_cant
                        factura_ex.monto_mercancia = round((factura_ex.monto_mercancia or 0.0) + monto_bloque, 2)
                        factura_ex.cbm_total = round((factura_ex.cbm_total or 0.0) + cbm_row, 4)
                        if not factura_ex.foto_factura_url and ruta_foto_inv:
                            factura_ex.foto_factura_url = ruta_foto_inv
                        if nota_final_str:
                            if factura_ex.notas_faltante and nota_final_str not in factura_ex.notas_faltante:
                                factura_ex.notas_faltante = f"{factura_ex.notas_faltante} | {nota_final_str}"
                            elif not factura_ex.notas_faltante:
                                factura_ex.notas_faltante = nota_final_str
                        if current_items:
                            _crear_items(db, factura_ex.id, current_items, inv_no, cliente_codigo, img_index, result)
                else:
                    nueva = FacturaInventario(
                        cliente_id=cliente_db.id,
                        contenedor_id=contenedor_actual.id,
                        numero_factura=inv_no,
                        monto_mercancia=round(monto_bloque, 2),
                        cbm_total=round(cbm_row, 4),
                        cantidad_esperada=total_cant,
                        foto_factura_url=ruta_foto_inv,
                        notas_faltante=nota_final_str,
                        import_hash=file_hash,
                    )
                    db.add(nueva)
                    db.flush()
                    if current_items:
                        _crear_items(db, nueva.id, current_items, inv_no, cliente_codigo, img_index, result)
                    result.facturas_procesadas += 1

                current_items, notas_bloque = [], []
                bloque_inicio = row_idx + 1
                fotos_usadas_bloque = set()
                cliente_fijado_en_bloque = False

            except SQLAlchemyError:
                raise
            except Exception as e:
                result.errores.append(RowError(row_idx, f"{type(e).__name__}: {e}"))

        fotos_huerfanas_guardadas = 0
        if _HUERFANAS_MODEL_OK and fotos_huerfanas:
            for media, frow, num_ocr in fotos_huerfanas:
                ruta = img_index.guardar(media, f"HUERFANA_{frow}", "_huerfanas", contenedor_actual.numero_interno)
                if ruta:
                    db.add(FotoComprobanteHuerfana(
                        contenedor_id=contenedor_actual.id,
                        ruta_foto=ruta,
                        numero_ocr=num_ocr,
                        fila_excel=frow,
                    ))
                    fotos_huerfanas_guardadas += 1

        db.commit()
        wb.close()

        if pdf_content:
            facturas_creadas = db.query(FacturaInventario).filter(FacturaInventario.contenedor_id == contenedor_actual.id).all()
            cierres_esperados = [f.numero_factura for f in facturas_creadas]
            huerfanas_pdf = procesar_pdf_adjunto(
                pdf_bytes=pdf_content,
                db=db,
                contenedor_actual=contenedor_actual,
                cierres_esperados=cierres_esperados,
                img_index=img_index,
                rangos_filas_por_factura=rangos_filas_por_factura,
                min_col_fotos=min_col_fotos,
                medias_excel_ya_usadas=set(foto_por_factura.values()),
            )
            fotos_huerfanas_guardadas += huerfanas_pdf

        if fotos_huerfanas_guardadas:
            result.warnings.append(RowError(-1, f"{fotos_huerfanas_guardadas} foto(s) huérfanas."))

    except Exception as e:
        db.rollback()
        raise ValueError(f"Error de BD, revertido: {e}")

    return result.as_dict()


def _crear_items(db: Session, factura_id: int, items: list[dict], inv_no: str, cliente_codigo: str, img_index: ImageIndex, stats: ProcessResult):
    for it in items:
        ruta = img_index.guardar(it.get("foto_media"), f"ITEM_{inv_no}", cliente_codigo, inv_no)
        db.add(ItemFactura(
            factura_id=factura_id,
            descripcion_original=it["descripcion_original"],
            descripcion_traducida=it["descripcion_traducida"],
            cantidad=it["cantidad"],
            medidas_caja=it["medida"],
            cbm_caja=round(it["cbm"], 4),
            peso_unitario=round(it.get("peso_unitario", 0.0), 2),
            peso_total=round(it.get("peso_total", 0.0), 2),
            foto_articulo_url=ruta,
        ))
        stats.articulos_procesados += 1


def _huella_items(items: list[dict]) -> tuple:
    return tuple(sorted((it.get("descripcion_original") or "", it.get("cantidad", 0), it.get("medida") or "") for it in items))


def _huella_items_db(items_db) -> tuple:
    return tuple(sorted((it.descripcion_original or "", it.cantidad, it.medidas_caja or "") for it in items_db))


def procesar_pdf_adjunto(
    pdf_bytes: bytes,
    db: Session,
    contenedor_actual: Contenedor,
    cierres_esperados: list[str],
    img_index: Optional[ImageIndex] = None,
    rangos_filas_por_factura: Optional[dict[str, list[tuple[int, int]]]] = None,
    min_col_fotos: int = 14,
    medias_excel_ya_usadas: Optional[set[str]] = None,
) -> int:
    """
    1. Convierte todo el PDF a fotos .JPG ligeras (~100 KB).
    2. Ejecuta OCR con rescate 180° y guarda las no coincidentes en FotoComprobanteHuerfana.
    3. Rescate Estricto: Si una factura sigue sin foto, revisa ÚNICAMENTE sus filas propias
       del Excel (b_ini <= frow <= b_fin) y solo asigna si el OCR confirma el número.
    """
    huerfanas_pdf_count = 0
    try:
        paginas_jpg = convertir_pdf_bytes_a_lista_jpg(pdf_bytes)

        def _worker_ocr_pdf(i, jpg_b):
            num_final, num_crudo, metodo = leer_numero_ocr_pdf(jpg_b, cierres_esperados=cierres_esperados)
            if "180°" in metodo:
                jpg_b = _rotar_bytes_180(jpg_b)
            return i, jpg_b, num_final, num_crudo, metodo

        resultados_ocr = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(_worker_ocr_pdf, idx, jpg_b) for idx, jpg_b in paginas_jpg]
            for future in concurrent.futures.as_completed(futures):
                resultados_ocr.append(future.result())

        resultados_ocr.sort(key=lambda x: x[0])

        for i, jpg_bytes, num_factura, num_crudo, _metodo in resultados_ocr:
            asignada = False
            if num_factura:
                factura = db.query(FacturaInventario).filter(
                    FacturaInventario.numero_factura == num_factura,
                    FacturaInventario.contenedor_id == contenedor_actual.id,
                ).first()

                if factura and not factura.foto_factura_url:
                    cliente_cod = factura.cliente.codigo_cliente if factura.cliente else "DESCONOCIDO"
                    if img_index:
                        ruta_pdf = img_index.guardar_bytes(jpg_bytes, f"PDF_INV_{num_factura}", cliente_cod, num_factura, ".jpg")
                    else:
                        h = hashlib.md5(jpg_bytes).hexdigest()[:12]
                        base_path = os.path.join(
                            "static", "images", sanitize_folder_name(cliente_cod, "cliente"), sanitize_folder_name(num_factura, "factura")
                        )
                        os.makedirs(base_path, exist_ok=True)
                        ruta_fisica = os.path.join(base_path, f"PDF_INV_{num_factura}_{h}.jpg")
                        with open(ruta_fisica, "wb") as f:
                            f.write(jpg_bytes)
                        ruta_pdf = ruta_fisica.replace("\\", "/")

                    if ruta_pdf:
                        factura.foto_factura_url = ruta_pdf
                        asignada = True

            if not asignada and _HUERFANAS_MODEL_OK and img_index:
                ruta_h = img_index.guardar_bytes(
                    jpg_bytes, f"PDF_HUERFANA_PAG_{i + 1}", "_huerfanas", contenedor_actual.numero_interno, ".jpg"
                )
                if ruta_h:
                    db.add(FotoComprobanteHuerfana(
                        contenedor_id=contenedor_actual.id,
                        ruta_foto=ruta_h,
                        numero_ocr=num_crudo or num_factura,
                        fila_excel=i + 1,
                    ))
                    huerfanas_pdf_count += 1

        db.flush()

        # ── RESCATE ESTRICTO EN FILAS DEL EXCEL (SOLO DENTRO DEL BLOQUE Y CONFIRMADO POR OCR) ──
        if img_index and rangos_filas_por_factura:
            facturas_sin_foto_db = db.query(FacturaInventario).filter(
                FacturaInventario.contenedor_id == contenedor_actual.id,
                (FacturaInventario.foto_factura_url.is_(None)) | (FacturaInventario.foto_factura_url == ""),
            ).all()

            fotos_excel_derecha = img_index.fotos_comprobante(min_col=min_col_fotos)
            usadas = set(medias_excel_ya_usadas or set())

            if facturas_sin_foto_db and fotos_excel_derecha:
                for fac_db in facturas_sin_foto_db:
                    inv_faltante = fac_db.numero_factura
                    rangos = rangos_filas_por_factura.get(inv_faltante, [])
                    if not rangos:
                        continue

                    candidatas_bloque = []
                    for frow, media in fotos_excel_derecha:
                        if media in usadas:
                            continue
                        for b_ini, b_fin in rangos:
                            if b_ini <= frow <= b_fin:
                                candidatas_bloque.append((abs(frow - b_fin), frow, media))
                                break

                    if not candidatas_bloque:
                        continue

                    candidatas_bloque.sort(key=lambda x: x[0])
                    media_elegida = None

                    for _dist, frow, media in candidatas_bloque:
                        _, _, num_ocr = _procesar_una_foto(img_index._file_bytes, media, frow, cierres_esperados)
                        if num_ocr == inv_faltante:
                            media_elegida = media
                            break

                    if media_elegida:
                        cli_cod = fac_db.cliente.codigo_cliente if fac_db.cliente else "DESCONOCIDO"
                        ruta_rescate = img_index.guardar(media_elegida, f"INV_{inv_faltante}", cli_cod, inv_faltante)
                        if ruta_rescate:
                            fac_db.foto_factura_url = ruta_rescate
                            usadas.add(media_elegida)

        db.commit()
    except Exception as e:
        logger.error("Error procesando PDF adjunto: %s", e, extra={"row": "-"})

    return huerfanas_pdf_count