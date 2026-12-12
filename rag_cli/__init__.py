"""rag_cli: a standalone CLI wrapping the ``raganything`` library.

The public entry point is :func:`rag_cli.cli.main`, registered as the ``rag``
console script. The package is intentionally thin: it maps ``rag`` subcommands
onto :class:`raganything.RAGAnything` and :class:`raganything.Parser` calls and
degrades gracefully when the optional ``raganything`` dependency is absent.
"""

__version__ = "0.1.0"
__all__ = ["__version__"]
