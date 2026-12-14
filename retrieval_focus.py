"""Recognize the attribute being asked about, independently of the document IDs.

Only retrieval uses the expanded representation. The raw question still goes to
the cross-encoder, policy checks and answer generator.
"""
from dataclasses import dataclass
import re

from knowledge_routing import route_question


@dataclass(frozen=True)
class Focus:
    keywords: str
    anchors: str

    def matches(self, item: dict) -> bool:
        title = re.sub(r"^【[^】]+】", "", item.get("title") or "")
        return bool(re.search(self.anchors, title + "\n" + item.get("content", "")))


# More specific actions take precedence over broad requests such as "how to".
# Each rule carries search vocabulary and the corresponding document attribute.
# Never add rule conclusions, eligibility, amounts, dates or identifiers.
_TIME = r"时效|多久|多长时间|几天|多少天|何时|什么时候|时间|期限|时限"
_FAILURE = r"失败|没成功|不成功|异常|报错|重试"
_PROGRESS = r"进度|进展|状态|哪一步"
_TRACKING = r"单号|运单|快递号|物流号|跟踪号"
_FREIGHT = r"运费|邮费|邮资|快递费|寄回费用|退回费用"
_FIELDS = {
    "订单": (
        (r"取消|撤销|撤单", "取消订单", r"取消|撤销|撤单"),
        (r"地址|收件|收货人", "收货地址", r"地址|收件|收货人"),
        (_FAILURE, "支付失败", _FAILURE),
        (r"支付方式|付款|支付时间|扣款", "付款时间 支付方式", r"付款时间|支付时间|支付方式|付款方式"),
        (_PROGRESS, "交易状态", r"交易状态|订单状态"),
        (r"历史|记录|列表|订单号|下单", "订单列表", r"列表|订单号|历史订单"),
    ),
    "物流": (
        (r"破|损|坏|凭证", "包裹破损", r"破损|损坏|破裂|损毁"),
        (r"停滞|不更新|没更新|未更新|没动|不动|不变|没变化|运输进度", "物流停滞", r"停滞|未更新|不更新|延误|运输进度"),
        (r"签收|没收到", "签收异常", r"签收|未收到"),
        (_TRACKING, "快递运单编号", _TRACKING),
        (_TIME, "配送时效", r"时效|耗时|预计|天内|工作日|送达时间"),
        (r"位置|在哪|到哪|怎么查|追踪|轨迹", "包裹位置", r"位置|轨迹|追踪|在途"),
    ),
    "退款": (
        (r"取消|撤销|撤回|不想", "撤销退款申请", r"取消|撤销|撤回"),
        (_FAILURE, "退款失败", _FAILURE),
        (r"账户|帐户|银行卡|支付渠道|原卡|退到哪|退回哪|退到.*卡", "退款账户 支付渠道", r"账户|渠道|银行卡|原卡"),
        (_PROGRESS, "退款进度", r"进度|进展|处理状态"),
        (_TIME + r"|到账|原路", "退款到账", r"工作日|原路|到账时间|到账时效|天内"),
        (r"如何|怎么|发起|申请|入口", "申请退款 入口", r"入口|提交申请|发起|办理流程"),
    ),
    "退货": (
        (_FREIGHT, "退货运费", _FREIGHT),
        (_TRACKING + r"|填.*物流|物流.*填", "寄回 物流单号", _TRACKING),
        (_TIME, "退货期限 签收", r"期限|时限|起算|天内|工作日"),
        (r"质量|损坏|坏了|故障|换货", "质量异常 退换货", r"质量|换货|损坏|故障"),
        (r"地址|寄.*哪|退到哪", "退货寄回地址", r"地址|退货仓|收件人"),
        (r"无理由|条件|要求|能退|完好", "退货条件", r"无理由|条件|完好"),
    ),
    "发票": (
        (r"抬头|税号|纳税人", "发票抬头 税号", r"抬头|税号|纳税人"),
        (r"邮件|邮箱|发送|收票", "发票 电子邮箱", r"邮箱|邮件|收票"),
        (r"下载|保存|导出", "电子发票 下载", r"下载|导出|保存"),
        (_FAILURE + r"|有误", "开票失败", _FAILURE + r"|有误"),
        (_PROGRESS + "|" + _TIME, "开票申请进度", r"进度|进展|状态|时效"),
        (r"办理|申请|条件|怎么|如何", "申请电子发票", r"办理|申请|开具"),
    ),
}


def query_focus(query: str) -> Focus | None:
    # No rewriting of identifiers, long contextual messages or mixed intents.
    if len(query) > 96 or re.search(r"[a-zA-Z0-9_-]|[；;。]|以及|同时|或者|还是|另外|并且|不考虑|无需|除外", query):
        return None
    # A negated action must not turn into positive search advice. For contrastive
    # or compound requests leave both the embedding and ranking untouched.
    if re.search(r"不(?:要|用|必|想|打算|需要)(?:再)?(?:取消|撤销|撤回|下载|寄回)|而是|[，,]?(?:只想|只查|仅查|改查)", query):
        return None
    topic = route_question(query).library
    for pattern, keywords, anchors in _FIELDS.get(topic, ()):
        if re.search(pattern, query):
            return Focus(keywords, anchors)
    return None


def semantic_query(query: str, focus: Focus | None) -> str:
    if focus is None or focus.keywords in query:
        return query.strip()
    return f"{query.strip()} {focus.keywords}"


def prioritize(rows: list[dict], focus: Focus | None, limit: int) -> list[dict]:
    """Stable within each tier. Never admit a document that failed the retrieval gate."""
    if focus is not None:
        rows = sorted(rows, key=lambda row: not focus.matches(row))
    return rows[:limit]
