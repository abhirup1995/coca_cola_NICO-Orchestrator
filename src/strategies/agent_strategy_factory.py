from .single_agent_rag_strategy_v2 import SingleAgentRAGStrategyV2
from .maf_agent_service_strategy import MafAgentServiceStrategy
from .maf_lite_strategy import MafLiteStrategy
from .agent_strategies import AgentStrategies

class AgentStrategyFactory:
    @staticmethod
    async def get_strategy(key: str):
        """
        Return an instance of the strategy class corresponding to the given key.
        """
        if key == AgentStrategies.SINGLE_AGENT_RAG.value:
            return await SingleAgentRAGStrategyV2.create()
        if key == AgentStrategies.MAF_AGENT_SERVICE.value:
            return MafAgentServiceStrategy()
        if key == AgentStrategies.MAF_LITE.value:
            return MafLiteStrategy()
        raise ValueError(f"Unknown strategy key: {key}")
