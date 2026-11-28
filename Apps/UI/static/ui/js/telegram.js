// Copyright NGGT.LightKeeper. All Rights Reserved.

import { deleteJson, getJson, postJson, putJson } from './api.js';
import { clearErrors, escHtml, setBusy, showErrors, toast, toastError } from './common.js';

// Telegram block.
// Show the Telegram state of the account: claim a username, confirm it with the code from the bot,
// or disconnect it. Used by the onboarding and the profile pages.
export function mountTelegramBlock($container, options) {
  const settings = options || {};
  let status = null;

  function usernameForm(value) {
    return `
      <form class="form" data-tg-username>
        <div class="field">
          <label for="tgUsername">Telegram username</label>
          <input class="input" id="tgUsername" name="telegram_username" placeholder="@username" value="${escHtml(value || '')}" maxlength="33" autocomplete="off">
          <span class="field-hint">Find it in your Telegram settings.</span>
        </div>
        <div class="form-actions"><button type="submit" class="btn btn-primary">Save</button></div>
      </form>`;
  }

  function pendingBlock() {
    const name = escHtml(status.telegram_username);
    const steps = status.bot_available
      ? `<ol class="small">
           <li>Open <a href="${escHtml(status.bot_link)}" target="_blank" rel="noopener">@${escHtml(status.bot_username)}</a> while signed in as @${name}.</li>
           <li>Tap Start or send a message to get a code.</li>
           <li>Enter the code below. It expires in 10 minutes.</li>
         </ol>`
      : '<p class="muted small">The Telegram bot is unavailable. Try linking Telegram later.</p>';

    return `
      <div class="row">
        <strong>@${name}</strong>
        <span class="badge badge-warning">Unverified</span>
        <button type="button" class="btn btn-ghost btn-sm" data-tg-change>Edit</button>
      </div>
      ${steps}
      <form class="form" data-tg-confirm>
        <div class="field">
          <label for="tgCode">Code from the bot</label>
          <input class="input code-input" id="tgCode" name="code" inputmode="numeric" maxlength="6" placeholder="000000" autocomplete="one-time-code">
        </div>
        <div class="form-actions"><button type="submit" class="btn btn-primary">Verify</button></div>
      </form>`;
  }

  function verifiedBlock() {
    return `
      <div class="row">
        <span class="badge badge-success">Verified</span>
        <strong>@${escHtml(status.telegram_username)}</strong>
      </div>
      <p class="muted small">You will receive sign-in codes and survey invitations here.</p>
      <button type="button" class="btn btn-sm" data-tg-disconnect>Unlink</button>`;
  }

  function render(editing) {
    if (editing || !status.telegram_username) {
      $container.html(usernameForm(status.telegram_username));
    } else {
      $container.html(status.verified ? verifiedBlock() : pendingBlock());
    }
    if (settings.onChange) {
      settings.onChange(status);
    }
  }

  async function load() {
    try {
      status = await getJson('/api/v1/me/telegram/');
      render(false);
    } catch (error) {
      $container.html(`<p class="field-error">${escHtml(error.message)}</p>`);
    }
  }

  $container.on('submit', '[data-tg-username]', async function onSaveUsername(event) {
    event.preventDefault();
    const $form = $(this);
    const $button = $form.find('button[type=submit]');
    clearErrors($form);
    setBusy($button, true);
    try {
      status = await putJson('/api/v1/me/telegram/', { telegram_username: $form.find('[name=telegram_username]').val() });
      render(false);
    } catch (error) {
      setBusy($button, false);
      showErrors($form, error);
    }
  });

  $container.on('submit', '[data-tg-confirm]', async function onConfirm(event) {
    event.preventDefault();
    const $form = $(this);
    const $button = $form.find('button[type=submit]');
    clearErrors($form);
    setBusy($button, true);
    try {
      status = await postJson('/api/v1/me/telegram/confirm/', { code: $form.find('[name=code]').val() });
      toast('Telegram verified.', 'success');
      render(false);
    } catch (error) {
      setBusy($button, false);
      showErrors($form, error);
    }
  });

  $container.on('click', '[data-tg-change]', function onChange() {
    render(true);
  });

  $container.on('click', '[data-tg-disconnect]', async function onDisconnect() {
    try {
      status = await deleteJson('/api/v1/me/telegram/');
      toast('Telegram unlinked.');
      render(false);
    } catch (error) {
      toastError(error);
    }
  });

  return load();
}
