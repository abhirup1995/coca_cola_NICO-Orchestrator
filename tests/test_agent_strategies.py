"""Tests for the AgentStrategies enum (src/strategies/agent_strategies.py)."""

import pytest
from strategies.agent_strategies import AgentStrategies


class TestAgentStrategiesEnum:
    """Verify the supported strategy keys."""

    def test_single_agent_rag_exists(self):
        assert AgentStrategies.SINGLE_AGENT_RAG.value == "single_agent_rag"

    def test_maf_agent_service_exists(self):
        assert AgentStrategies.MAF_AGENT_SERVICE.value == "maf_agent_service"

    def test_maf_lite_exists(self):
        assert AgentStrategies.MAF_LITE.value == "maf_lite"

    def test_only_supported_strategies_are_registered(self):
        assert {strategy.value for strategy in AgentStrategies} == {
            "single_agent_rag", "maf_agent_service", "maf_lite",
        }

    # --- Removed members ---

    def test_single_agent_rag_v1_removed(self):
        with pytest.raises(AttributeError):
            _ = AgentStrategies.SINGLE_AGENT_RAG_V1

    def test_maf_old_key_removed(self):
        """The bare ``MAF`` enum key was renamed to ``MAF_AGENT_SERVICE``."""
        with pytest.raises(AttributeError):
            _ = AgentStrategies.MAF
