class PaperFigureError(ValueError):
    """An actionable input, verification, or rendering failure."""


class MissingCapability(PaperFigureError):
    """Required capability is unavailable; keep the task incomplete."""


class SourceConflict(PaperFigureError):
    """An accepted source was edited and requires reconciliation."""

