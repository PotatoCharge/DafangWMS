"""Dirección del negocio en el CRUD de clientes."""

import unittest

from fastapi import HTTPException

from app.models import Cliente, Usuario
from app.routes.clientes import (
    ClienteCreateUpdate,
    actualizar_cliente,
    crear_cliente_manual,
    obtener_perfil_cliente,
    obtener_todos_los_clientes,
)
from tests.helpers import cerrar_sesion, nueva_sesion


def _usuario_admin():
    return Usuario(
        username="admin",
        password_hash="x",
        rol="admin",
        activo=True,
        permisos="{}",
    )


def _usuario_tenant(codigo):
    return Usuario(
        username=f"tenant-{codigo}",
        password_hash="x",
        rol="cliente",
        codigo_cliente_asignado=codigo,
        activo=True,
        permisos="{}",
    )


class TestClientesDireccion(unittest.TestCase):
    def setUp(self):
        self.db = nueva_sesion()
        self.admin = _usuario_admin()

    def tearDown(self):
        cerrar_sesion(self.db)

    def _crear(self, codigo="CLI-1", direccion="Av. Principal 123"):
        crear_cliente_manual(
            ClienteCreateUpdate(
                codigo_cliente=codigo,
                nombre=f"Cliente {codigo}",
                telefono="000",
                direccion=direccion,
            ),
            db=self.db,
        )
        return self.db.query(Cliente).filter(Cliente.codigo_cliente == codigo).one()

    def test_crear_cliente_guarda_direccion(self):
        cliente = self._crear(direccion="  Calle 5, Galpón 2  ")
        self.assertEqual(cliente.direccion, "Calle 5, Galpón 2")

    def test_crear_cliente_sin_direccion(self):
        crear_cliente_manual(
            ClienteCreateUpdate(
                codigo_cliente="CLI-2",
                nombre="Cliente sin dirección",
                telefono="000",
            ),
            db=self.db,
        )
        cliente = self.db.query(Cliente).filter(Cliente.codigo_cliente == "CLI-2").one()
        self.assertIsNone(cliente.direccion)

    def test_direccion_solo_espacios_es_none(self):
        cliente = self._crear(direccion="   ")
        self.assertIsNone(cliente.direccion)

    def test_actualizar_direccion(self):
        cliente = self._crear()
        actualizar_cliente(
            cliente.id,
            ClienteCreateUpdate(
                codigo_cliente=cliente.codigo_cliente,
                nombre=cliente.nombre,
                telefono=cliente.telefono,
                direccion="Nueva dirección 456",
            ),
            db=self.db,
        )
        self.db.refresh(cliente)
        self.assertEqual(cliente.direccion, "Nueva dirección 456")

    def test_actualizar_sin_direccion_conserva_la_anterior(self):
        cliente = self._crear(direccion="Dirección original")
        actualizar_cliente(
            cliente.id,
            ClienteCreateUpdate(
                codigo_cliente=cliente.codigo_cliente,
                nombre="Nombre actualizado",
                telefono="111",
            ),
            db=self.db,
        )
        self.db.refresh(cliente)
        self.assertEqual(cliente.direccion, "Dirección original")

    def test_actualizar_direccion_vacia_la_borra(self):
        cliente = self._crear(direccion="Dirección original")
        actualizar_cliente(
            cliente.id,
            ClienteCreateUpdate(
                codigo_cliente=cliente.codigo_cliente,
                nombre=cliente.nombre,
                telefono=cliente.telefono,
                direccion="",
            ),
            db=self.db,
        )
        self.db.refresh(cliente)
        self.assertIsNone(cliente.direccion)

    def test_listado_y_perfil_incluyen_direccion(self):
        self._crear(codigo="CLI-1", direccion="Av. Principal 123")

        listado = obtener_todos_los_clientes(
            db=self.db, current_user=self.admin, limit=20
        )
        self.assertEqual(listado["items"][0]["direccion"], "Av. Principal 123")

        perfil = obtener_perfil_cliente(
            "CLI-1", db=self.db, current_user=self.admin
        )
        self.assertEqual(perfil["cliente"]["direccion"], "Av. Principal 123")

    def test_tenant_solo_ve_la_direccion_de_su_cliente(self):
        self._crear(codigo="CLI-A", direccion="Dirección A")
        self._crear(codigo="CLI-B", direccion="Dirección B")
        tenant = _usuario_tenant("CLI-A")

        listado = obtener_todos_los_clientes(
            db=self.db, current_user=tenant, limit=20
        )
        self.assertEqual([item["codigo"] for item in listado["items"]], ["CLI-A"])
        self.assertEqual(listado["items"][0]["direccion"], "Dirección A")

        with self.assertRaises(HTTPException) as contexto:
            obtener_perfil_cliente("CLI-B", db=self.db, current_user=tenant)
        self.assertEqual(contexto.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
