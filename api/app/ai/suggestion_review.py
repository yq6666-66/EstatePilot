"""Review hints for model prose. Keep the original suggestion visible and unmodified."""

import re


def review_hints(task: str, text: str, source: str) -> list[str]:
    hints = []
    # Exclude explicit negations before checking for a positive assertion.
    uncertain = re.compile(
        r"(?:尚未|未(?:标注|注明|说明|登记)?|无(?:内部期限或)?|不|没有|并非|是否|不能推断)(?:已(?:经)?)?逾期"
    )
    if "逾期" in uncertain.sub("", text) and "逾期" not in uncertain.sub("", source):
        hints.append("原文没有说明已逾期，请核对任务状态。")
    if task == "follow_up":
        action, marker, draft = text.partition("给客户的草稿")
        if (
            not marker
            or "下一步" not in action
            or len(re.findall(r"[？?]", draft)) != 1
            or not draft.rstrip().endswith(("？", "?"))
        ):
            hints.append("请将经纪人下一步与给客户的一句问话分开。")
        if "内部" in source and re.search(r"内部|提醒|到期|截止", draft):
            hints.append("客户问句可能包含内部提醒，请确认对外措辞。")
        if re.search(r"未说明是否需要|需求尚未确认|是否需要.{0,6}(?:不明|未知)", source) and re.search(
            r"先(?:向|找|联系|与)(?:房东|业主|物业)", action
        ):
            hints.append("先向客户确认是否有需求，再向房东或物业核对条件。")
    if task == "handover":
        for state in ("已退回", "已撤回", "已接收"):
            if state in text and state not in source:
                hints.append("请核对交接是否已经完成相应操作。")
                break
    if task == "advisor" and "待核实" in source and "待核实" not in text:
        hints.append("原文含待核实房源，请核对分组和缺少的依据。")
    if task == "advisor":
        target = re.search(r"目标(?:月租|价|租金)[是约为\s]*(\d+)元", source)
        if target:
            for part in re.split(r"\n|(?=第[一二三四五六七八九\d]+套|另[一套])", text):
                rent = None
                claim = re.search(r"(未超|没超|不超|低于|正好等于)(?:过)?目标", part)
                if claim:
                    rents = re.findall(r"月租[是为\s]*(\d+)元", part[: claim.start()])
                    rent = rents[-1] if rents else None
                if rent and int(rent) > int(target[1]):
                    hints.append("月租高于目标价，请核对差额，并单独比较通常上限。")
                    break
    return hints
