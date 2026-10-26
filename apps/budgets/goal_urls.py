"""Savings goals at /planning/goals/: the sinking fund pages over funds of kind goal."""

from .models import FundKind
from .urls import fund_patterns

urlpatterns = fund_patterns("goal", FundKind.GOAL)
