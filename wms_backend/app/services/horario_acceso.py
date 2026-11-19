"""Control de horario de acceso y cierre total para usuarios con rol visor."""

from datetime import datetime, time
import json
import re
from typing import Any, Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models import ConfiguracionHorarioVisores, Usuario
from app.utils import formatear_hora_12h

DIAS_SEMANA_LABELS = {
    0: "Lun",
    1: "Mar",
    2: "Mié",
    3: "Jue",
    4: "Vie",
    5: "Sáb",
    6: "Dom",
}

HORARIO_DEFAULT = {
    "habilitado": False,
    "bloqueo_total": False,
    "hora_inicio": "08:00",
    "hora_fin": "18:00",
    "dias_semana": [0, 1, 2, 3, 4],
}


class HorarioAccesoError(HTTPException):
    """Error HTTP 403 cuando un usuario visor opera fuera de su horario permitido o con acceso cerrado."""

    def __init__(self, detail: str):
        super().__init__(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=detail,
            headers={"X-Token-Error": "fuera_de_horario"},
        )


def obtener_hora_servidor() -> datetime:
    """Devuelve la fecha y hora local actual del servidor (aware)."""
    return datetime.now().astimezone()


def _formatear_zona_servidor(ahora_dt: datetime) -> str:
    offset = ahora_dt.strftime("%z") if ahora_dt.tzinfo else ""
    if len(offset) == 5:
        offset = f"{offset[:3]}:{offset[3:]}"
    tz_nombre = (ahora_dt.tzname() or "Local").strip()
    if offset:
        return f"{tz_nombre} (UTC{offset})"
    return tz_nombre


def normalizar_hora_hhmm(valor: Any) -> str:
    """Valida y normaliza una hora a formato 24h 'HH:MM'."""
    texto = str(valor or "").strip()
    coincidencia = re.fullmatch(r"(\d{1,2}):(\d{2})", texto)
    if not coincidencia:
        raise HTTPException(
            status_code=400,
            detail=f"Formato de hora inválido: '{texto}'. Usa HH:MM (24 horas).",
        )
    horas = int(coincidencia.group(1))
    minutos = int(coincidencia.group(2))
    if not (0 <= horas <= 23 and 0 <= minutos <= 59):
        raise HTTPException(
            status_code=400,
            detail=f"Hora fuera de rango: '{texto}'. Usa valores entre 00:00 y 23:59.",
        )
    return f"{horas:02d}:{minutos:02d}"


def parsear_hora_hhmm(valor: str) -> time:
    normalizada = normalizar_hora_hhmm(valor)
    horas, minutos = normalizada.split(":")
    return time(int(horas), int(minutos))


def _parsear_dias_crudo(raw: Any, estricto: bool = False) -> list[int]:
    if raw is None:
        return list(HORARIO_DEFAULT["dias_semana"])
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            if estricto:
                raise HTTPException(status_code=400, detail="Formato inválido para los días de la semana.")
            return list(HORARIO_DEFAULT["dias_semana"])

    if not isinstance(raw, (list, tuple, set)):
        if estricto:
            raise HTTPException(status_code=400, detail="Los días de la semana deben enviarse como una lista.")
        return list(HORARIO_DEFAULT["dias_semana"])

    dias_limpios = set()
    for item in raw:
        if isinstance(item, bool) or not isinstance(item, int) or not (0 <= item <= 6):
            if estricto:
                raise HTTPException(
                    status_code=400,
                    detail="Cada día de la semana debe ser un entero entre 0 (Lunes) y 6 (Domingo).",
                )
            continue
        dias_limpios.add(item)

    return sorted(dias_limpios)


def formatear_dias_texto(dias: list[int]) -> str:
    if not dias:
        return "Sin días seleccionados"
    if dias == [0, 1, 2, 3, 4, 5, 6]:
        return "Todos los días"
    if dias == [0, 1, 2, 3, 4]:
        return "Lun a Vie"
    if dias == [0, 1, 2, 3, 4, 5]:
        return "Lun a Sáb"
    return ", ".join(DIAS_SEMANA_LABELS[d] for d in dias if d in DIAS_SEMANA_LABELS)


def _leer_fila_config(db: Session) -> Optional[ConfiguracionHorarioVisores]:
    return (
        db.query(ConfiguracionHorarioVisores)
        .order_by(ConfiguracionHorarioVisores.id.asc())
        .first()
    )


def obtener_config_horario(db: Session, ahora: Optional[datetime] = None) -> dict:
    """Devuelve la configuración actual del horario de visores junto con el reloj del servidor."""
    config = _leer_fila_config(db)
    ahora_dt = ahora or obtener_hora_servidor()

    if config:
        habilitado = bool(config.habilitado)
        bloqueo_total = bool(getattr(config, "bloqueo_total", False))
        try:
            hora_inicio = normalizar_hora_hhmm(config.hora_inicio)
        except HTTPException:
            hora_inicio = HORARIO_DEFAULT["hora_inicio"]
        try:
            hora_fin = normalizar_hora_hhmm(config.hora_fin)
        except HTTPException:
            hora_fin = HORARIO_DEFAULT["hora_fin"]
        dias = _parsear_dias_crudo(config.dias_semana, estricto=False)
        actualizado_en = config.actualizado_en.isoformat() if config.actualizado_en else None
    else:
        habilitado = HORARIO_DEFAULT["habilitado"]
        bloqueo_total = HORARIO_DEFAULT["bloqueo_total"]
        hora_inicio = HORARIO_DEFAULT["hora_inicio"]
        hora_fin = HORARIO_DEFAULT["hora_fin"]
        dias = list(HORARIO_DEFAULT["dias_semana"])
        actualizado_en = None

    hora_srv_hhmm = ahora_dt.strftime("%H:%M")
    return {
        "habilitado": habilitado,
        "bloqueo_total": bloqueo_total,
        "hora_inicio": hora_inicio,
        "hora_fin": hora_fin,
        "dias_semana": dias,
        "dias_texto": formatear_dias_texto(dias),
        "hora_servidor_actual": hora_srv_hhmm,
        "hora_servidor_12h": formatear_hora_12h(hora_srv_hhmm),
        "dia_servidor_actual": ahora_dt.weekday(),
        "zona_horaria_servidor": _formatear_zona_servidor(ahora_dt),
        "actualizado_en": actualizado_en,
    }


def guardar_config_horario(
    db: Session,
    habilitado: bool,
    hora_inicio: str,
    hora_fin: str,
    dias_semana: list[int],
    bloqueo_total: Optional[bool] = None,
) -> dict:
    """Valida y guarda la configuración global del horario de visores."""
    inicio_norm = normalizar_hora_hhmm(hora_inicio)
    fin_norm = normalizar_hora_hhmm(hora_fin)
    t_inicio = parsear_hora_hhmm(inicio_norm)
    t_fin = parsear_hora_hhmm(fin_norm)

    if t_inicio >= t_fin:
        raise HTTPException(
            status_code=400,
            detail="La hora de inicio debe ser menor que la hora de fin.",
        )

    dias_limpios = _parsear_dias_crudo(dias_semana, estricto=True)
    if habilitado and not dias_limpios:
        raise HTTPException(
            status_code=400,
            detail="Debes seleccionar al menos un día de la semana cuando el horario está habilitado.",
        )

    config = _leer_fila_config(db)
    if not config:
        config = ConfiguracionHorarioVisores(id=1)
        db.add(config)

    config.habilitado = bool(habilitado)
    if bloqueo_total is not None:
        config.bloqueo_total = bool(bloqueo_total)
    config.hora_inicio = inicio_norm
    config.hora_fin = fin_norm
    config.dias_semana = json.dumps(dias_limpios)
    db.commit()
    db.refresh(config)

    return obtener_config_horario(db)


def guardar_bloqueo_total(db: Session, bloqueo_total: bool) -> dict:
    """Activa o desactiva el cierre total de acceso para visores sin alterar el horario guardado."""
    config = _leer_fila_config(db)
    if not config:
        config = ConfiguracionHorarioVisores(
            id=1,
            habilitado=HORARIO_DEFAULT["habilitado"],
            bloqueo_total=bool(bloqueo_total),
            hora_inicio=HORARIO_DEFAULT["hora_inicio"],
            hora_fin=HORARIO_DEFAULT["hora_fin"],
            dias_semana=json.dumps(HORARIO_DEFAULT["dias_semana"]),
        )
        db.add(config)
    else:
        config.bloqueo_total = bool(bloqueo_total)

    db.commit()
    db.refresh(config)
    return obtener_config_horario(db)


def evaluar_acceso_usuario(
    user: Optional[Usuario],
    db: Session,
    ahora: Optional[datetime] = None,
) -> dict:
    """Evalúa si el usuario puede acceder según cierre total y horario del servidor."""
    if not user or user.rol != "visor":
        return {
            "permitido": True,
            "restringido": False,
            "bloqueo_total": False,
            "exceptuado": False,
            "segundos_restantes": None,
        }

    if bool(getattr(user, "exceptuar_horario", False)):
        return {
            "permitido": True,
            "restringido": False,
            "bloqueo_total": False,
            "exceptuado": True,
            "segundos_restantes": None,
        }

    config = _leer_fila_config(db)
    if config and bool(getattr(config, "bloqueo_total", False)):
        return {
            "permitido": False,
            "restringido": True,
            "bloqueo_total": True,
            "exceptuado": False,
            "segundos_restantes": 0,
            "mensaje": (
                "Acceso cerrado temporalmente por el administrador "
                "(almacén cerrado / sin actividad)."
            ),
        }

    if not config or not config.habilitado:
        return {
            "permitido": True,
            "restringido": False,
            "bloqueo_total": False,
            "exceptuado": False,
            "segundos_restantes": None,
        }

    ahora_dt = ahora or obtener_hora_servidor()
    inicio_norm = normalizar_hora_hhmm(config.hora_inicio)
    fin_norm = normalizar_hora_hhmm(config.hora_fin)
    t_inicio = parsear_hora_hhmm(inicio_norm)
    t_fin = parsear_hora_hhmm(fin_norm)
    dias = _parsear_dias_crudo(config.dias_semana, estricto=False)

    hora_actual = ahora_dt.time().replace(tzinfo=None)
    dia_actual = ahora_dt.weekday()
    inicio_12h = formatear_hora_12h(inicio_norm)
    fin_12h = formatear_hora_12h(fin_norm)
    dias_txt = formatear_dias_texto(dias)
    hora_srv_12h = formatear_hora_12h(ahora_dt.strftime("%H:%M"))
    dia_nombre = DIAS_SEMANA_LABELS.get(dia_actual, "")

    if dia_actual not in dias or not (t_inicio <= hora_actual < t_fin):
        mensaje = (
            f"Acceso restringido fuera de horario. Horario permitido para visores: "
            f"{dias_txt}, de {inicio_12h} a {fin_12h} "
            f"(hora del servidor: {dia_nombre} {hora_srv_12h})."
        )
        return {
            "permitido": False,
            "restringido": True,
            "bloqueo_total": False,
            "exceptuado": False,
            "segundos_restantes": 0,
            "hora_inicio": inicio_norm,
            "hora_fin": fin_norm,
            "dias_semana": dias,
            "dias_texto": dias_txt,
            "mensaje": mensaje,
        }

    fin_dt = ahora_dt.replace(hour=t_fin.hour, minute=t_fin.minute, second=0, microsecond=0)
    segundos_restantes = max(1, int((fin_dt - ahora_dt).total_seconds()))

    return {
        "permitido": True,
        "restringido": True,
        "bloqueo_total": False,
        "exceptuado": False,
        "segundos_restantes": segundos_restantes,
        "hora_inicio": inicio_norm,
        "hora_fin": fin_norm,
        "dias_semana": dias,
        "dias_texto": dias_txt,
    }


def verificar_horario_acceso(
    user: Optional[Usuario],
    db: Session,
    ahora: Optional[datetime] = None,
) -> dict:
    """Verifica el acceso del usuario y lanza HorarioAccesoError si está restringido."""
    resultado = evaluar_acceso_usuario(user, db, ahora=ahora)
    if not resultado["permitido"]:
        raise HorarioAccesoError(resultado["mensaje"])
    return resultado
