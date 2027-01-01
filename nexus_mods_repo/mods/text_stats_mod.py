"""Text metrics computed offline."""
import re
META=dict(id="text_stats",title="Хронометраж текста",description="Считает слова и время выступления без отправки текста.",allowed_actions=["count"])

def handle(action,payload):
    if action!="count":
        return {"status":"blocked"}
    text=str(payload.get("text",""))[:200000]
    count=len(re.findall(r"\w+",text))
    return dict(status="ok",characters=len(text),words=count,seconds_at_120_wpm=(count+1)//2)
