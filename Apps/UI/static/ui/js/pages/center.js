// Copyright NGGT.LightKeeper. All Rights Reserved.

import { getJson, postJson } from '../api.js';
import { clearErrors, escHtml, formatDate, setBusy, showErrors, toast, toastError } from '../common.js';
import { enablePush, getPushState } from '../push.js';

// Employee center.
// Surveys to take, completed surveys and free-form feedback to HR.
$(function initCenterPage() {
  const STATUS_BADGES = { new: 'badge-info', in_progress: 'badge-warning', closed: 'badge-success' };

  function surveyRow(item) {
    const meta = [item.mode === 'anonymous' ? 'Anonymous' : 'Identified'];
    if (item.ends_at) {
      meta.push(`due ${formatDate(item.ends_at)}`);
    }
    return `
      <li class="survey-row">
        <div>
          <h3>${escHtml(item.title)}</h3>
          ${item.description ? `<p>${escHtml(item.description)}</p>` : ''}
          <span class="muted small">${meta.join(' · ')}</span>
        </div>
        <a class="btn btn-primary" href="/surveys/${item.id}/">${item.opened_at ? 'Resume' : 'Take survey'}</a>
      </li>`;
  }

  async function loadSurveys() {
    try {
      const data = await getJson('/api/v1/surveys/');
      $('#activeSurveys').removeClass('loading').html(data.active.length
        ? `<ul class="survey-list">${data.active.map(surveyRow).join('')}</ul>`
        : '<div class="empty">No active surveys.</div>');

      $('#completedSurveys').removeClass('loading').html(data.completed.length
        ? `<ul class="done-list">${data.completed.map(function completedItem(item) {
          return `<li><span>${escHtml(item.title)}</span><span class="muted small">${formatDate(item.completed_at)}</span></li>`;
        }).join('')}</ul>`
        : '<div class="empty">No completed surveys.</div>');
    } catch (error) {
      toastError(error);
    }
  }

  async function loadFeedback() {
    try {
      const items = await getJson('/api/v1/feedback/');
      $('#myFeedback').removeClass('loading').html(items.length
        ? items.map(function feedbackItem(item) {
          const reply = item.reply ? `<div class="feedback-reply"><strong>HR reply:</strong> ${escHtml(item.reply)}</div>` : '';
          return `
            <div class="feedback-item">
              <div class="row">
                <span class="badge">${escHtml(item.category_label)}</span>
                <span class="badge ${STATUS_BADGES[item.status] || ''}">${escHtml(item.status_label)}</span>
                <span class="muted small">${formatDate(item.created_on)}</span>
              </div>
              <div class="feedback-text">${escHtml(item.text)}</div>
              ${reply}
            </div>`;
        }).join('')
        : '<div class="empty">No signed feedback yet.</div>');
    } catch (error) {
      toastError(error);
    }
  }

  // Suggest the browser notifications until they are on here.
  async function showPushBanner() {
    const state = await getPushState();
    if (!state.supported || state.subscribed || state.permission === 'denied') {
      return;
    }
    $('#pushBanner').html(`
      <div class="alert">
        <div>Turn on browser notifications to hear about new surveys.</div>
        <button type="button" class="btn btn-sm" id="enablePushBtn">Enable</button>
      </div>`);
  }

  $('#pushBanner').on('click', '#enablePushBtn', async function onEnablePush() {
    setBusy($(this), true);
    try {
      await enablePush();
      toast('Notifications enabled.', 'success');
      $('#pushBanner').empty();
    } catch (error) {
      setBusy($(this), false);
      toastError(error);
    }
  });

  $('#feedbackForm').on('submit', async function onFeedback(event) {
    event.preventDefault();
    const $form = $(this);
    const $button = $form.find('button[type=submit]');
    const anonymous = $('#anonymous').prop('checked');
    clearErrors($form);
    setBusy($button, true);
    try {
      await postJson('/api/v1/feedback/', {
        category: $('#category').val(),
        text: String($('#feedbackText').val() || '').trim(),
        is_anonymous: anonymous
      });
      $form[0].reset();
      toast(anonymous ? 'Anonymous feedback sent.' : 'Feedback sent.', 'success');
      loadFeedback();
    } catch (error) {
      showErrors($form, error);
    } finally {
      setBusy($button, false);
    }
  });

  loadSurveys();
  loadFeedback();
  showPushBanner();
});
