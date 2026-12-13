"""A server-owned routing SOP. Library labels are part of the reviewed title."""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Route:
    domain: str
    intent: str
    library: str
    clarification: str = ""


# Domain, intent, collection, signals (most specific compound intents first).
SOP = (
    ("售后", "退货运费", "退货", r"退货运费|退回运费|寄回|退货.*运费|退换货.*邮费"),
    ("售后", "退款到账", "退款", r"退款.*(?:到账|原路|退到|几天|多久)|款项返还|钱退到|钱什么时候退"),
    ("交易", "发票办理", "发票", r"发票|开票|票据|税号|抬头"),
    ("售后", "退换资格", "退货", r"退货|退换|换货|无理由|退回商品|商品.*能退"),
    ("售后", "退款办理", "退款", r"退款|退钱|返款|退回款项|款项退回"),
    ("交易", "订单变更", "订单", r"订单.{0,6}取消|取消.{0,4}订单|撤销订单|修改地址|修改订单|收货地址|改地址"),
    ("履约", "配送查询", "物流", r"订单到哪了|运输进度|物流|快递|配送|运单|发货|签收|送达|包裹|到货"),
    ("交易", "订单查询", "订单", r"订单|下单|支付|付款|交易状态"),
)
LIBRARIES = frozenset(row[2] for row in SOP)
PREFIXES = tuple(f"【{x}】" for x in sorted(LIBRARIES))
ASK = "请补充咨询对象，例如退款到账、退货寄回、物流配送、订单变更或发票办理。"


def route_question(question: str) -> Route:
    text = re.sub(r"\s+", "", question)
    # Separate independent clauses; an order number alone is context, not a second intent.
    if re.fullmatch(r"(?:请问|麻烦问下)?(?:这个|那个|它|大概|还要)?(?:多久|多久能到|什么时候到|怎么退|怎么处理|能退吗|到哪了)[呢啊吗？?。]*", text):
        return Route("未确定", "澄清", "", ASK)
    hits = {}
    for part in re.split(r"[，,。；;？?]|以及|同时|另外|还有|还是|或者", text):
        for domain, intent, library, signals in SOP:
            if re.search(signals, part):
                hits[library] = Route(domain, intent, library)
                break
    if len(hits) > 1 and ("还是" in text or "或者" in text):
        return Route("多域", "澄清", "", ASK)
    if len(hits) > 1 and hits.get("订单") == Route("交易", "订单查询", "订单"):
        del hits["订单"]
    if len(hits) > 1:
        return Route("多域", "联合查询", "")
    return next(iter(hits.values()), Route("通用", "知识查询", ""))


def allowed_title(title: str, route: Route) -> bool:
    return not route.library or not title.startswith(PREFIXES) or title.startswith(f"【{route.library}】")


# Query expansion is lexical only. Never add guessed facts to the user question,
# vector request, reranker input, evidence checks or model messages.
_LEXICAL_HINTS = {
    "物流": ((r"多久|何时|几天", "配送 时效"), (r"哪|进度", "包裹 位置"),
           (r"损坏|损毁", "破损"), (r"不更新|没动", "停滞")),
    "订单": ((r"下单", "订单"), (r"记录|订单号", "列表"), (r"状态", "交易状态")),
    "退款": ((r"退钱|返款|款项", "退款"), (r"钱.*退|多久", "到账"),
           (r"退回.*卡|退到", "账户"), (r"取消|不想", "撤销"),
           (r"状态|进展", "进度"), (r"如何|怎么", "申请")),
    "退货": ((r"邮费|费用", "运费"), (r"多久|几天", "期限")),
    "发票": ((r"开票|票据", "发票"), (r"邮件", "邮箱"),
           (r"怎么|如何", "申请"), (r"多久|状态", "进度")),
}


def lexical_query(query: str) -> str:
    library = route_question(query).library
    hints = [terms for signal, terms in _LEXICAL_HINTS.get(library, ()) if re.search(signal, query)]
    return " ".join([query, *hints])
