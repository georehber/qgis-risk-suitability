import html
import os
from datetime import datetime

from .core import ahp, language, model
from .core.language import percent, tr

DATE_FORMATS = {"tr": "%d.%m.%Y %H:%M", "en": "%Y-%m-%d %H:%M"}
AHP_SOURCES = [
    ("Saaty, T. L. (2008). Decision making with the analytic hierarchy process. "
     "International Journal of Services Sciences, 1(1), 83-98."),
    ("Ágoston, K. C., Csató, L. (2021). Inconsistency thresholds for incomplete pairwise comparison matrices. "
     "arXiv:2102.10558 (RI, n = 4-10)."),
    ("Çoban, V. (2023). Analysis of Consistency Indices of Pairwise Comparison Methods. Erzincan University "
     "Journal of Science and Technology, 16(2), 384-405. doi:10.18185/erzifbed.1241221 (RI, n = 3)."),
]
SENSITIVITY_SOURCE = (
    "Chen, Y., Yu, J., Khan, S. (2010). Spatial sensitivity analysis of multi-criteria weights in GIS-based land "
    "suitability evaluation. Environmental Modelling & Software, 25(12), 1582-1591. "
    "doi:10.1016/j.envsoft.2010.06.001")
STYLE = ("body{font-family:Segoe UI,Arial,sans-serif;color:#1c2530;max-width:900px;margin:32px auto;"
         "padding:0 16px;line-height:1.5}h1{font-size:24px;color:#1D3F8F}h2{font-size:18px;color:#1D3F8F;"
         "margin-top:28px}table{border-collapse:collapse;width:100%}th,td{border:1px solid #d5dbe3;"
         "padding:6px 8px;text-align:left}th{background:#eef3fa}td.n,th.n{text-align:right}"
         ".k{display:inline-block;width:14px;height:14px;margin-right:6px;vertical-align:-2px}"
         ".s{color:#5a6675;font-size:13px}div.t{overflow-x:auto}")


def esc(text):
    return html.escape(str(text))


def num(value, decimals=2):
    return model.format_number(value, decimals)


def report_path(raster_path):
    return os.path.splitext(raster_path)[0] + tr("_rapor.html")


def table(head, rows, numeric=()):
    def cell(tag, i, text):
        return f"<{tag} class='n'>{text}</{tag}>" if i in numeric else f"<{tag}>{text}</{tag}>"
    out = "<div class='t'><table><tr>" + "".join(cell("th", i, esc(h)) for i, h in enumerate(head)) + "</tr>"
    for r in rows:
        out += "<tr>" + "".join(cell("td", i, c) for i, c in enumerate(r)) + "</tr>"
    return out + "</table></div>"


def build(info, criteria, params, out, result_type, comparison=None, square_metres=False, when=None):
    when = when or datetime.now()
    parts = [f"<h1>{esc(tr('Risk & Uygunluk Analizi Raporu'))}</h1>",
             f"<p class='s'>{when.strftime(DATE_FORMATS[language.current()])}</p>", f"<h2>{esc(tr('Ayarlar'))}</h2>",
             table([tr("Ayar"), tr("Değer")], [(esc(a), esc(b)) for a, b in info])]
    names = [c[0] for c in criteria]
    parts += [f"<h2>{esc(tr('Kriterler ve ağırlıklar'))}</h2>",
              table([tr("Kriter"), tr("Ağırlık"), tr("Sınıflar ve puanlar")],
                    [(esc(n), percent(num(w)), esc(t)) for n, w, t in criteria], (1,)),
              f"<p class='s'>{esc(tr('Hesap: her piksel için Σ (puan × ağırlık) / Σ ağırlık.'))}</p>"]
    if comparison is not None:
        parts.append(_ahp_section(names, comparison))
    parts.append(_class_section(params, out, result_type, square_metres))
    if out.sensitivity and out.sensitivity_pixels:
        parts.append(_sensitivity_section(names, criteria, params, out))
    refs = (AHP_SOURCES if comparison is not None else []) + ([SENSITIVITY_SOURCE] if out.sensitivity else [])
    if refs:
        parts.append(f"<h2>{esc(tr('Kaynaklar'))}</h2><ul>" + "".join(f"<li>{esc(r)}</li>" for r in refs) + "</ul>")
    return ("<!DOCTYPE html><html lang='" + language.current() + "'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{esc(tr('Risk & Uygunluk Analizi Raporu'))}</title><style>{STYLE}</style></head><body>"
            + "".join(parts) + "</body></html>")


def _ahp_section(names, r):
    n = len(names)
    rows = [[esc(names[i])] + [ahp.scale_text(r.matrix[i, j]) for j in range(n)] + [num(r.weights[i], 4)]
            for i in range(n)]
    text = f"<h2>{esc(tr('AHP ikili karşılaştırma'))}</h2>"
    text += table([""] + names + [tr("Ağırlık")], rows, tuple(range(1, n + 2)))
    if n > 2:
        verdict = tr("Tutarlı (sınır 0,10).") if r.consistent else tr("Tutarlılık oranı 0,10 sınırının üzerinde.")
        text += (f"<p>λmax = {num(r.lambda_max, 4)}, CI = {num(r.ci, 4)}, RI = {num(r.ri, 4)}, "
                 f"<b>CR = {num(r.cr, 4)}</b>. {esc(verdict)}</p>")
    return text + f"<p class='s'>{esc(tr('Ağırlıklar özvektör yöntemiyle hesaplandı.'))}</p>"


def _class_section(params, out, result_type, square_metres):
    labels = model.result_labels(params.score_min, params.score_max)
    colors = model.result_colors(result_type)
    head = [tr("Sınıf"), tr("Piksel"), tr("Oran")] + ([tr("Alan (ha)")] if square_metres else [])
    rows = []
    for label, color, count in zip(labels, colors, out.counts):
        row = [f"<span class='k' style='background:{color}'></span>{esc(label)}", num(count),
               percent(num(100 * count / out.valid))]
        if square_metres:
            row.append(num(count * params.res ** 2 / 10000))
        rows.append(row)
    note = tr("Puanlar: en düşük {a}, en yüksek {b}, ortalama {c}.").format(
        a=num(out.vmin), b=num(out.vmax), c=num(out.mean))
    return f"<h2>{esc(tr('Sınıfların dağılımı'))}</h2>{table(head, rows, (1, 2, 3))}<p>{esc(note)}</p>"


def _sensitivity_section(names, criteria, params, out):
    rows = []
    for k in range(0, len(out.sensitivity), 2):
        i, low, a = out.sensitivity[k]
        _, high, b = out.sensitivity[k + 1]
        rows.append((esc(names[i]), percent(num(criteria[i][1])),
                     percent(num(100 * low)), percent(num(100 * a / out.sensitivity_pixels)),
                     percent(num(100 * high)), percent(num(100 * b / out.sensitivity_pixels))))
    note = tr("Her kriterin ağırlığı sırayla %{p} azaltıldı ve artırıldı, diğer ağırlıklar toplam %100 kalacak "
              "biçimde orantılı ayarlandı. Oranlar, sonuç sınıfı değişen piksellerin payıdır. Yüksek oran, "
              "sonucun o ağırlığa daha bağlı olduğunu gösterir. Tüm kriterlerde verisi olan {n} piksel "
              "karşılaştırıldı.").format(p=num(params.sensitivity), n=num(out.sensitivity_pixels))
    return (f"<h2>{esc(tr('Ağırlık duyarlılığı'))}</h2>" +
            table([tr("Kriter"), tr("Ağırlık"), tr("Azaltılmış"), tr("Sınıfı değişen"), tr("Artırılmış"),
                   tr("Sınıfı değişen")], rows, (1, 2, 3, 4, 5)) + f"<p class='s'>{esc(note)}</p>")
