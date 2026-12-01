"""Usuários. Por enquanto só garante um administrador para registrar quem criou cada pedido.

O login com senha (bcrypt) e os perfis entram na Fase 12. Até lá, o sistema usa este
administrador como usuário atual. O hash "!" não corresponde a nenhuma senha, então
ninguém consegue entrar com ele quando o login existir: a Fase 12 deve pedir para
definir a senha no primeiro acesso.
"""
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.models import User

logger = logging.getLogger(__name__)

DEFAULT_ADMIN_USERNAME = "admin"
NO_PASSWORD_HASH = "!"


def ensure_default_admin(session: Session) -> User:
    """Devolve o primeiro administrador ativo; cria um se ainda não existir nenhum."""
    admin = session.scalars(
        select(User)
        .where(User.role == "admin", User.active.is_(True))
        .order_by(User.id)
        .limit(1)
    ).first()
    if admin is not None:
        return admin
    admin = User(
        name="Administrador",
        username=DEFAULT_ADMIN_USERNAME,
        password_hash=NO_PASSWORD_HASH,
        role="admin",
    )
    session.add(admin)
    session.flush()
    logger.info("Usuário administrador padrão criado: id=%s", admin.id)
    return admin
