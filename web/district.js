import { esc, api } from "./state.js";

const TONE = {
  approved: "ok",
  approved_with_conditions: "ok",
  rejected: "bad",
};

export function initDistrictWorkbench(container, { onCreateFolder, onToast }) {
  let lastSearch = null;
  let selected = new Set();
  let lastOzp = null;
  let lastBrief = "";

  container.innerHTML = `
    <div class="district-wrap">
      <div class="district-head">
        <h1>同區申請篩選與 OZP 法定註釋</h1>
        <p class="meta">先按地區／圖則篩出同區有用申請，再一鍵整合背景對比表與現行 OZP 分區限制。</p>
      </div>
      <section class="district-card">
        <h2>1. OZP 法定註釋分區高亮</h2>
        <form id="ozp-form" class="district-form">
          <input id="ozp-plan" placeholder="現行圖則編號，例如 S/K1/30" required />
          <input id="ozp-zone" placeholder="分區代碼或名稱，例如 C、R(A)、OU" />
          <select id="ozp-lang" aria-label="語言">
            <option value="EN">英文 Notes (EN)</option>
            <option value="TC">中文註釋 (TC)</option>
          </select>
          <button type="submit" class="primary">抓取並高亮分區</button>
        </form>
        <div id="ozp-result"></div>
      </section>
      <section class="district-card">
        <h2>2. 同區規劃申請快速篩選與背景整合</h2>
        <form id="district-form" class="district-form">
          <input id="dist-query" placeholder="地區／前綴，例如 K1、A/K1/、S/K1/28" required />
          <input id="dist-keyword" placeholder="用途關鍵字，例如 hostel / 食肆 / hotel" />
          <select id="dist-decision" aria-label="決定篩選">
            <option value="all">全部決定</option>
            <option value="approved_any">批准／附條件批准</option>
            <option value="rejected">拒絕</option>
            <option value="deferred">延期</option>
            <option value="unknown">未決定／未載明</option>
          </select>
          <input id="dist-year" type="number" min="1990" max="2100" placeholder="起始年份" />
          <button type="submit" class="primary">搜尋同區申請</button>
        </form>
        <div id="dist-summary" class="meta"></div>
        <div id="dist-actions" class="district-actions" hidden>
          <button id="dist-compare" class="primary" disabled>整合已選案例背景（0）</button>
          <button id="dist-copy-brief" hidden>複製整合簡報 (Markdown)</button>
        </div>
        <div id="dist-list"></div>
        <div id="dist-compare-out"></div>
      </section>
    </div>
  `;

  const q = (sel) => container.querySelector(sel);

  function renderOzp(data) {
    lastOzp = data;
    const zones = data.matched_zones || [];
    const chips = (data.zones || [])
      .map(
        (z) =>
          `<button type="button" class="zone-chip" data-zone-pick="${esc(z.code || z.name)}">${esc(z.code ? `${z.code} · ${z.name}` : z.name)} (p.${esc(z.start_page)})</button>`,
      )
      .join("");
    const cards = zones
      .map((z) => {
        const restricts = (z.highlighted_restrictions || [])
          .map(
            (r) =>
              `<li><strong>${esc(r.kind)}</strong> · p.${esc(r.page)}：<q>${esc(r.excerpt)}</q></li>`,
          )
          .join("");
        return `<article class="fact">
          <div class="fact-head"><h4>${esc(z.code ? `${z.code} — ${z.name}` : z.name)}</h4><span class="meta">p.${esc(z.start_page)}–${esc(z.end_page)}</span></div>
          ${z.planning_intention ? `<p><strong>規劃意向：</strong>${esc(z.planning_intention)}</p>` : ""}
          ${restricts ? `<ul class="cites">${restricts}</ul>` : '<p class="meta">此分區未檢出 PR / GFA / mPD / 層數關鍵字句，請查閱原件。</p>'}
        </article>`;
      })
      .join("");
    q("#ozp-result").innerHTML = `
      <div class="banner">${esc(data.plan_no)}（${esc(data.lang)}，共 ${esc(data.pages)} 頁，<a href="${esc(data.source_url)}" target="_blank" rel="noopener">官方 PDF ↗</a>）<br>${esc(data.notice)}</div>
      <div class="zone-chips">${chips}</div>
      ${cards || '<p class="meta">找不到相符分區，可點選上方分區標籤。</p>'}
    `;
    q("#ozp-result")
      .querySelectorAll("[data-zone-pick]")
      .forEach((btn) => {
        btn.onclick = () => {
          q("#ozp-zone").value = btn.dataset.zonePick;
          q("#ozp-form").requestSubmit();
        };
      });
  }

  function updateCompareBtn() {
    const btn = q("#dist-compare");
    btn.textContent = `整合已選案例背景（${selected.size}）`;
    btn.disabled = selected.size === 0 || selected.size > 10;
  }

  function renderSearch(data) {
    lastSearch = data;
    selected.clear();
    lastBrief = "";
    q("#dist-copy-brief").hidden = true;
    q("#dist-compare-out").innerHTML = "";
    const s = data.summary;
    q("#dist-summary").innerHTML = `<div class="banner">共 ${esc(s.total)} 宗（批准 ${esc(s.approved)}、拒絕 ${esc(s.rejected)}、延期 ${esc(s.deferred)}、其他／未載明 ${esc(s.other_or_unknown)}）。<br>${esc(data.notice)}</div>`;
    q("#dist-actions").hidden = data.items.length === 0;
    updateCompareBtn();
    q("#dist-list").innerHTML = data.items
      .slice(0, 80)
      .map(
        (i) => `<label class="dist-row">
          <input type="checkbox" data-case-check="${esc(i.case_no)}" />
          <span class="dist-case">${esc(i.case_no)}</span>
          <span class="decision ${TONE[i.decision_group] || ""}">${esc(i.decision_label)}</span>
          <span class="meta">${esc(i.plan_no || "—")} · ${esc(i.decision_date || i.received_date || "—")}</span>
          <span class="dist-use">${esc(i.applied_use_tc || i.applied_use_en || "—")}</span>
        </label>`,
      )
      .join("");
    q("#dist-list")
      .querySelectorAll("[data-case-check]")
      .forEach((cb) => {
        cb.onchange = () => {
          if (cb.checked) selected.add(cb.dataset.caseCheck);
          else selected.delete(cb.dataset.caseCheck);
          updateCompareBtn();
        };
      });
  }

  function renderComparison(data) {
    lastBrief = data.brief_markdown || "";
    q("#dist-copy-brief").hidden = !lastBrief;
    const rows = (data.cases || [])
      .map((c) => {
        const meetings = (c.meetings || [])
          .map(
            (m) =>
              `<li>${esc(m.decision_date || "—")} · 第 ${esc(m.meet_no || "—")} 次 ${esc(m.authority || "")}：<strong>${esc(m.decision_label)}</strong>${m.minutes_en ? ` <a href="${esc(m.minutes_en)}" target="_blank" rel="noopener">會議記錄 ↗</a>` : ""}</li>`,
          )
          .join("");
        return `<tr>
          <td><strong>${esc(c.case_no)}</strong><br><button type="button" data-import-case="${esc(c.case_no)}">＋ 建立資料夾</button></td>
          <td>${esc(c.plan_no || "—")}</td>
          <td>${esc(c.location_tc || c.location_en || "—")}</td>
          <td>${c.site_area_m2 != null ? `約 ${esc(Math.round(c.site_area_m2).toLocaleString())} m²` : "未載明"}</td>
          <td>${esc(c.applied_use_tc || c.applied_use_en || "—")}</td>
          <td><span class="decision ${TONE[c.decision_group] || ""}">${esc(c.decision_label)}</span><br><span class="meta">${esc(c.latest_decision_date || "—")}</span></td>
          <td><ul class="cites">${meetings || "<li>無會議紀錄</li>"}</ul></td>
        </tr>`;
      })
      .join("");
    q("#dist-compare-out").innerHTML = `
      <h3>已整合背景對比表（${esc((data.cases || []).length)} 宗）</h3>
      <div class="table-scroll">
        <table class="compare-table">
          <thead><tr><th>編號</th><th>圖則</th><th>地址</th><th>申報面積</th><th>申請用途</th><th>最新決定</th><th>會議紀錄與出處</th></tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>
    `;
    q("#dist-compare-out")
      .querySelectorAll("[data-import-case]")
      .forEach((btn) => {
        btn.onclick = () => onCreateFolder(btn.dataset.importCase);
      });
  }

  q("#ozp-form").onsubmit = async (e) => {
    e.preventDefault();
    q("#ozp-result").innerHTML = '<p class="meta">正在抓取並解析官方 OZP Notes PDF…</p>';
    try {
      const data = await api("/api/ozp/notes", {
        method: "POST",
        body: JSON.stringify({
          plan_no: q("#ozp-plan").value.trim(),
          zone: q("#ozp-zone").value.trim() || null,
          lang: q("#ozp-lang").value,
        }),
      });
      renderOzp(data);
    } catch (err) {
      q("#ozp-result").innerHTML = `<p class="error">${esc(err.message)}</p>`;
    }
  };

  q("#district-form").onsubmit = async (e) => {
    e.preventDefault();
    q("#dist-summary").textContent = "正在檢索同區規劃申請…";
    try {
      const yr = q("#dist-year").value.trim();
      const data = await api("/api/district/search", {
        method: "POST",
        body: JSON.stringify({
          query: q("#dist-query").value.trim(),
          keyword: q("#dist-keyword").value.trim() || null,
          decision: q("#dist-decision").value,
          year_from: yr ? Number(yr) : null,
        }),
      });
      renderSearch(data);
    } catch (err) {
      q("#dist-summary").innerHTML = `<p class="error">${esc(err.message)}</p>`;
    }
  };

  q("#dist-compare").onclick = async () => {
    const caseNos = Array.from(selected);
    if (!caseNos.length) return;
    q("#dist-compare-out").innerHTML = '<p class="meta">正在拉取各宗官方申請詳情並整合…</p>';
    try {
      const ozpZone = lastOzp?.matched_zones?.[0]
        ? { plan_no: lastOzp.plan_no, ...lastOzp.matched_zones[0] }
        : null;
      const data = await api("/api/district/compare", {
        method: "POST",
        body: JSON.stringify({ case_nos: caseNos, ozp_zone: ozpZone }),
      });
      renderComparison(data);
    } catch (err) {
      q("#dist-compare-out").innerHTML = `<p class="error">${esc(err.message)}</p>`;
    }
  };

  q("#dist-copy-brief").onclick = async () => {
    if (!lastBrief) return;
    try {
      await navigator.clipboard.writeText(lastBrief);
      onToast("已複製 Markdown 整合簡報");
    } catch {
      onToast("無法存取剪貼簿，請於開發者工具複製");
    }
  };
}
