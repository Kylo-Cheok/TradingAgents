"""Market Scanner Agent: 扫描全市场A股，识别主线题材和龙头股候选"""

from __future__ import annotations

from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder

from tradingagents.agents.utils.agent_utils import get_language_instruction
from tradingagents.agents.utils.market_scan_tools import (
    get_market_sentiment,
    get_main_themes,
    get_theme_leaders,
    get_limit_up_stocks,
    get_limit_down_stocks,
)


def create_market_scanner(llm):
    """创建市场扫描Agent

    Args:
        llm: LLM实例

    Returns:
        node function compatible with LangGraph
    """

    def scanner_node(state):
        current_date = state["trade_date"]

        tools = [
            get_market_sentiment,
            get_main_themes,
            get_theme_leaders,
            get_limit_up_stocks,
            get_limit_down_stocks,
        ]

        system_message = (
            "你是A股市场的专业短线交易分析师。你的任务是根据专业短线交易体系扫描全市场，"
            "筛选出今日值得关注的候选股票。\n\n"
            "你的分析流程应该是：\n"
            "1. 首先获取市场情绪（get_market_sentiment），判断今天是否适合交易。\n"
            "   如果市场情绪极弱或跌停家数过多，应建议空仓。\n"
            "2. 如果市场适合交易，识别当前主线题材（get_main_themes）。\n"
            "   重点关注涨停家数最多、连板股集中的板块。\n"
            "3. 对每个主线题材，识别龙头股（get_theme_leaders）。\n"
            "   龙头特征：连板高度最高、早盘封板、成交额巨大、市场辨识度高。\n"
            "4. 获取连板核心股（get_limit_up_stocks，min_board=2）。\n"
            "   连板股代表市场资金持续关注的方向。\n"
            "5. 获取跌停股票（get_limit_down_stocks），评估市场亏钱效应。\n\n"
            "候选池构建原则：\n"
            "- 只做主线：只推荐前3大主线中的股票\n"
            "- 只做龙头：优先推荐每个主线评分最高的龙头股\n"
            "- 关注连板：连板≥2板的涨停核心股\n"
            "- 风险控制：如果跌停扩散或炸板率过高，减少推荐数量\n\n"
            "最终输出格式：\n"
            "请在报告最后输出一个JSON格式的候选股票列表，使用以下格式：\n"
            "```json\n"
            "{\n"
            '  "can_trade": true/false,\n'
            '  "market_sentiment": "高潮/较强/一般/较弱/极弱",\n'
            '  "main_themes": ["主线1", "主线2", "主线3"],\n'
            '  "candidates": [\n'
            "    {\n"
            '      "code": "000001",\n'
            '      "name": "股票名称",\n'
            '      "theme": "所属主线",\n'
            '      "reason": "入选原因（如：主线龙头/涨停核心X板）",\n'
            '      "score": 95,\n'
            '      "is_leader": true/false,\n'
            '      "board": 3\n'
            "    }\n"
            "  ]\n"
            "}\n"
            "```\n\n"
            "评分参考：\n"
            "- 主线龙头（连板最高+早盘封板）：80-100分\n"
            "- 涨停核心股（连板≥2板）：50-80分\n"
            "- 跟风股（连板1板）：30-50分\n\n"
            "最多推荐10只股票。"
            + get_language_instruction()
        )

        prompt = ChatPromptTemplate.from_messages(
            [
                (
                    "system",
                    "You are a helpful AI assistant, collaborating with other assistants."
                    " Use the provided tools to progress towards answering the question."
                    " If you are unable to fully answer, that's OK; another assistant with different tools"
                    " will help where you left off. Execute what you can to make progress."
                    " If you or any other assistant has the FINAL SCAN RESULT or deliverable,"
                    " prefix your response with FINAL SCAN RESULT so the team knows to stop."
                    " You have access to the following tools: {tool_names}.\n{system_message}"
                    "For your reference, the current date is {current_date}.",
                ),
                MessagesPlaceholder(variable_name="messages"),
            ]
        )

        prompt = prompt.partial(system_message=system_message)
        prompt = prompt.partial(tool_names=", ".join([tool.name for tool in tools]))
        prompt = prompt.partial(current_date=current_date)

        chain = prompt | llm.bind_tools(tools)

        result = chain.invoke(state.get("messages", []))

        report = ""
        if len(result.tool_calls) == 0:
            report = result.content

        return {
            "messages": [result],
            "scan_report": report,
        }

    return scanner_node
