"""deperz — обратимая псевдонимизация ПДн для безопасной отправки текста в зарубежные LLM."""

from .core import Deperz
from .spans import Span

__version__ = "0.1.0"

__all__ = ["Deperz", "Span", "__version__"]
