"""Render the published E3 figure from the CSV files alone."""
import csv
from collections import Counter
from math import ceil
from pathlib import Path
from statistics import median


def plot(out):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import font_manager, pyplot as plt

    def read(name):
        with (out/name).open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))

    ops, records, (s,) = read("operations.csv"), read("records.csv"), read("summary.csv")
    font = Path("/System/Library/Fonts/PingFang.ttc")
    if font.exists():
        font_manager.fontManager.addfont(font)
        plt.rcParams["font.family"] = font_manager.FontProperties(fname=font).get_name()
    else:
        plt.rcParams["font.family"] = ["Noto Sans CJK TC", "Noto Sans CJK SC", "DejaVu Sans"]
    navy, teal, orange, grey = "#19394B", "#167A79", "#AC5A30", "#516B78"
    plt.rcParams.update({"font.size": 11, "text.color": navy, "xtick.color": grey,
                         "ytick.color": navy, "axes.spines.top": False, "axes.spines.right": False,
                         "axes.spines.left": False, "axes.spines.bottom": False})
    fig = plt.figure(figsize=(13.6, 9), facecolor="#F5F7F6")
    fig.text(.052,.925,"三人雙秤  /  使用者切換與紀錄歸屬",size=23,weight="bold")
    fig.text(.053,.875,f"H4 v0.2　 E3 本機模擬　｜　20 輪 × 50 次　｜　隨機種子 {s['seed']}　｜　水秤 PostgreSQL RPC，食物秤 D3 模擬",color=grey)
    for x, title, value in [
        (.052,"實際換人（不含初綁）",s["switches"]+" 次"),
        (.29,"雙秤綁定不符",f"{s['binding_errors']} / {len(ops):,}"),
        (.52,"已核對紀錄中的錯歸",s["wrong_owner"]+" / "+s["comparable"]),
        (.76,"非預期操作結果",s["failures"]+" 次")]:
        fig.text(x,.805,title,color=grey)
        fig.text(x,.746,value,size=21,weight="bold")
    def pane(rect, title):
        ax = fig.add_axes(rect, facecolor="none")
        ax.set_title(title, loc="left", fontsize=14, pad=15, color=navy, weight="bold")
        ax.tick_params(length=0, pad=7)
        return ax
    ax = pane([.09,.435,.36,.213],"各使用者的實際紀錄（筆）")
    counts = Counter((a["actual_owner"],a["device"]) for a in records if a["missing"]=="0")
    users = ["T1","T2","T3"]
    for offset, device, label, c in [(-.18,"water","飲水待確認",teal),(.18,"food","食物含吃前",orange)]:
        bars=ax.barh([i+offset for i in range(3)],[counts[u,device] for u in users],height=.3,color=c,label=label)
        ax.bar_label(bars,padding=5)
    ax.set_yticks(range(3),users)
    ax.invert_yaxis()
    ax.set_xticks([])
    ax.margins(x=.17)
    ax.legend(loc="upper left",bbox_to_anchor=(-.03,-.02),ncol=2,frameon=False,fontsize=10)
    ax = pane([.635,.435,.294,.213],"暫停後的處理結果（事件數）")
    vals = [int(s["resumed_pending"]),int(s["resume_attempts"])-int(s["resumed_pending"]),
            int(s["incomplete"]),int(s["open_end"])]
    bars=ax.barh(["恢復並待確認","恢復未建紀錄","跨日未完成","輪末仍暫停"], vals,
                 color=[teal,"#76B7AF",orange,"#9AAEB6"],height=.55)
    ax.bar_label(bars,padding=6)
    ax.invert_yaxis()
    ax.set_xticks([])
    ax.margins(x=.18)
    ax=pane([.09,.132,.84,.16],"每輪操作耗時（毫秒）")
    rounds=sorted({int(row["trial"]) for row in ops})
    times=[sorted(float(r["latency_ms"]) for r in ops if int(r["trial"])==i) for i in rounds]
    ax.yaxis.grid(color="#D6E0E1",linewidth=.7)
    ax.set_axisbelow(True)
    ax.plot(rounds,[v[ceil(.95*len(v))-1] for v in times],"-o",color=orange,label="P95",ms=4)
    ax.plot(rounds,[median(v) for v in times],"-o",color=teal,label="中位數",ms=4)
    ax.set_ylim(bottom=0)
    ax.set_xticks(rounds)
    ax.margins(x=.015)
    ax.legend(loc="lower right",bbox_to_anchor=(1,1.02),ncol=2,frameon=False)
    fig.text(.053,.043,"耗時包含本機操作處理，不含事後稽核、網路與硬體。每輪獨立重設，未完成事件不算成功恢復。",size=10,color=grey)
    fig.savefig(out/"e3.png",dpi=180)
    plt.close(fig)


if __name__ == "__main__":
    plot(Path(__file__).parent/"e3_results")
