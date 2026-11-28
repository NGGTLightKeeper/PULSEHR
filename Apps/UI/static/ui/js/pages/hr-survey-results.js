// Copyright NGGT.LightKeeper. All Rights Reserved.

import { getJson, postJson } from '../api.js';
import { confirmDialog, escHtml, formatDate, percent, setBusy, toastError } from '../common.js';
import { barsHtml, enpsClass, enpsSplitHtml, histogramHtml } from '../charts.js';

// Badge colors of the survey statuses.
const STATUS_BADGES = { draft: '', scheduled: 'badge-info', active: 'badge-accent', closed: 'badge-success' };

// Survey results.
// Participation, eNPS, channels, departments and the results of every question.
$(function initResultsPage() {
  const surveyId = $('#resultsPage').data('survey-id');
  const $results = $('#results');

  function kpi(label, value, note) {
    return `
      <section class="card kpi">
        <span class="kpi-label">${label}</span>
        <span class="kpi-value">${value}</span>
        <span class="kpi-note">${note}</span>
      </section>`;
  }

  function formatScore(score) {
    if (score === null || score === undefined) {
      return '—';
    }
    return score > 0 ? `+${score}` : String(score);
  }

  function headerHtml(data) {
    const survey = data.survey;
    const mode = survey.mode === 'anonymous'
      ? `<span class="badge badge-success">Anonymous · threshold ${data.min_group_size}</span>`
      : '<span class="badge badge-info">Identified</span>';
    const dates = [
      survey.published_at ? `Published ${formatDate(survey.published_at)}` : '',
      survey.ends_at ? `Due ${formatDate(survey.ends_at)}` : '',
      survey.closed_at ? `Closed ${formatDate(survey.closed_at)}` : ''
    ].filter(Boolean).join(' · ');
    return `<span class="badge ${STATUS_BADGES[survey.status]}">${escHtml(survey.status_label)}</span>${mode}<span class="muted small">${dates}</span>`;
  }

  function kpisHtml(data) {
    const participation = data.participation;
    const push = data.push_response;
    return `
      <div class="grid grid-4">
        ${kpi('Invited', participation.invited, `Opened: ${participation.opened}`)}
        ${kpi('Completed', participation.completed, `response rate ${percent(participation.rate)}`)}
        ${kpi('eNPS', data.enps ? formatScore(data.enps.score) : '—', data.enps ? `Ratings: ${data.enps.total}` : 'No eNPS question or responses')}
        ${kpi('Completion within 24 hours of a push', percent(push.rate), `${push.responded} of ${push.notified} push recipients · target ≥ 50%`)}
      </div>`;
  }

  function channelsHtml(channels) {
    return `
      <section class="card card-flush">
        <div class="card-head" style="padding:16px 20px 0"><h3>Notification channels</h3></div>
        <div class="table-wrap">
          <table class="table">
            <thead><tr><th>Channel</th><th class="num">Sent</th><th class="num">Opened</th><th class="num">Completed</th></tr></thead>
            <tbody>${channels.map(function channelRow(item) {
              return `<tr><td>${escHtml(item.label)}</td><td class="num">${item.sent}</td><td class="num">${item.clicked}</td><td class="num">${item.completed}</td></tr>`;
            }).join('')}</tbody>
          </table>
        </div>
      </section>`;
  }

  function departmentsHtml(rows, hasEnps) {
    if (!rows.length) {
      return '';
    }
    return `
      <section class="card card-flush">
        <div class="card-head" style="padding:16px 20px 0"><h3>Departments</h3></div>
        <div class="table-wrap">
          <table class="table">
            <thead><tr><th>Department</th><th class="num">Invited</th><th class="num">Completed</th><th class="num">Response rate</th>${hasEnps ? '<th class="num">eNPS</th>' : ''}</tr></thead>
            <tbody>${rows.map(function departmentRow(row) {
              let enps = '';
              if (hasEnps) {
                enps = row.hidden
                  ? '<td class="num"><span class="badge" title="Too few responses to protect anonymity">Hidden</span></td>'
                  : `<td class="num ${enpsClass(row.enps && row.enps.score)}"><strong>${formatScore(row.enps && row.enps.score)}</strong></td>`;
              }
              return `<tr><td>${escHtml(row.name)}</td><td class="num">${row.invited}</td><td class="num">${row.completed}</td><td class="num">${percent(row.rate)}</td>${enps}</tr>`;
            }).join('')}</tbody>
          </table>
        </div>
      </section>`;
  }

  function questionHtml(question) {
    let body = '';
    if (question.options) {
      body = barsHtml(question.options.map((option) => ({ label: option.text, count: option.count, percent: option.percent })));
    } else if (question.distribution) {
      const average = question.average === null ? '—' : String(question.average);
      const labels = question.min_label || question.max_label
        ? `<div class="scale-labels"><span>${escHtml(question.min_label)}</span><span>${escHtml(question.max_label)}</span></div>`
        : '';
      const enps = question.enps
        ? `<div style="margin-top:14px"><div class="row" style="margin-bottom:8px"><strong>eNPS: <span class="${enpsClass(question.enps.score)}">${formatScore(question.enps.score)}</span></strong></div>${enpsSplitHtml(question.enps)}</div>`
        : '';
      body = `<div class="muted small">Average: <strong>${average}</strong></div>${histogramHtml(question.distribution, question.kind === 'enps')}${labels}${enps}`;
    } else {
      body = question.texts.length
        ? `<div class="text-answers">${question.texts.map((text) => `<div class="text-answer">${escHtml(text)}</div>`).join('')}</div>`
        : '<div class="empty">No free-text responses.</div>';
    }
    return `
      <section class="card">
        <div class="card-head">
          <h3>${question.number}. ${escHtml(question.text)}</h3>
          <span class="badge">Responses: ${question.answered}</span>
        </div>
        ${body}
      </section>`;
  }

  function render(data) {
    $('#surveyTitle').text(data.survey.title);
    $('#surveyMeta').html(headerHtml(data));
    $('#closeBtn').toggleClass('hidden', !['active', 'scheduled'].includes(data.survey.status));
    document.title = `${data.survey.title} · PULSEHR`;

    const hidden = data.hidden
      ? `<div class="alert alert-warning"><div><strong>Answers are hidden to protect anonymity.</strong>
          <div class="small muted">Results will appear after ${data.min_group_size} responses. So far: ${data.responses}.</div></div></div>`
      : '';
    const enpsBlock = data.enps
      ? `<section class="card"><div class="card-head"><h3>eNPS: <span class="${enpsClass(data.enps.score)}">${formatScore(data.enps.score)}</span></h3></div>${enpsSplitHtml(data.enps)}</section>`
      : '';

    $results.html(`
      ${hidden}
      ${kpisHtml(data)}
      ${enpsBlock}
      <div class="grid grid-2">
        ${channelsHtml(data.channels)}
        ${departmentsHtml(data.departments, data.questions.some((question) => question.kind === 'enps') || Boolean(data.enps))}
      </div>
      ${data.questions.map(questionHtml).join('')}`);
  }

  async function load() {
    try {
      render(await getJson(`/api/v1/hr/surveys/${surveyId}/analytics/`));
    } catch (error) {
      $results.html(`<div class="card empty">${escHtml(error.message)}</div>`);
    }
  }

  $('#csvLink').attr('href', `/api/v1/hr/surveys/${surveyId}/export/?type=csv`);
  $('#xlsxLink').attr('href', `/api/v1/hr/surveys/${surveyId}/export/?type=xlsx`);
  $('#settingsLink').attr('href', `/hr/surveys/${surveyId}/edit/`);

  $('#refreshBtn').on('click', async function onRefresh() {
    setBusy($(this), true);
    await load();
    setBusy($(this), false);
  });

  $('#closeBtn').on('click', async function onClose() {
    const confirmed = await confirmDialog({
      title: 'Close this survey?',
      message: 'Employees will no longer be able to answer. Pending reminders will be canceled.',
      confirmText: 'Close survey',
      danger: true
    });
    if (!confirmed) {
      return;
    }
    try {
      await postJson(`/api/v1/hr/surveys/${surveyId}/close/`);
      load();
    } catch (error) {
      toastError(error);
    }
  });

  load();
});
