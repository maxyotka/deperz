"""deperz — обратимая деперсонализация ПДн (идентификаторы и словарь замены) для LLM по 152-ФЗ."""

from .compliance import (
    RKN140_METHOD_IDENTIFIERS,
    RKN140_METHOD_SURROGATES,
    AuditLog,
    AuditRecord,
    Vault,
    VaultDecryptionError,
    VaultExpiredError,
)
from .core import Deperz
from .spans import Span
from .surrogates import SurrogateGenerator

__version__ = "0.2.0"

__all__ = [
    "AuditLog",
    "AuditRecord",
    "Deperz",
    "RKN140_METHOD_IDENTIFIERS",
    "RKN140_METHOD_SURROGATES",
    "Span",
    "SurrogateGenerator",
    "Vault",
    "VaultDecryptionError",
    "VaultExpiredError",
    "__version__",
]
