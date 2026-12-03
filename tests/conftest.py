"""Configuración de pytest.

Fija una DATABASE_URL ficticia ANTES de importar la API (el engine se crea al
importar), de modo que los tests jamás toquen la base de datos real,
aunque tengas un .env con credenciales.
"""

import os

os.environ["DATABASE_URL"] = "postgresql://test:test@localhost:5432/test"