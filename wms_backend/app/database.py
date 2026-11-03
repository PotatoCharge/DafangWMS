import os
import sys
from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base
from sqlalchemy.orm import sessionmaker

load_dotenv()

SQLALCHEMY_DATABASE_URL = os.getenv("DATABASE_URL")

if not SQLALCHEMY_DATABASE_URL:
    print("ERROR FATAL: La variable de entorno DATABASE_URL no está configurada en el archivo .env", file=sys.stderr)
    sys.exit(1)
    
# Motor con soporte para SQLite (demo/tests) y PostgreSQL.
connect_args = {}
if SQLALCHEMY_DATABASE_URL.startswith("sqlite"):
    # FastAPI ejecuta endpoints sync en un threadpool; SQLite necesita esto
    # para poder compartir la conexión entre hilos en desarrollo/demo.
    connect_args["check_same_thread"] = False

engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args=connect_args,
    pool_pre_ping=True,  # Verifica si la conexión sigue viva antes de cada consulta
    pool_recycle=300     # Refresca las conexiones cada 5 minutos para evitar cortes de SSL por inactividad
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()