"""Require a fresh document and actual application readiness after navigation."""
import json
from uuid import uuid4


def navigate(run, host):
    # A unique URL prevents a previously rendered page from satisfying readiness
    # if navigation times out before the new document is committed.
    url=host.rstrip('/')+'/?qa_navigation='+uuid4().hex
    recovered=False
    try:
        run('open',url)
    except RuntimeError as exc:
        message=str(exc).lower()
        # Restoring an in-document hash route may abort Chromium's original
        # navigation wait. The fresh URL and app/style checks below must still
        # pass; an abort alone never counts as successful navigation.
        if not any(value in message for value in ('timed out','os error 10060','net::err_aborted')):raise
        recovered=True
    # The app now restores its active view in the hash. Preserve the unique
    # document query check while allowing that in-document route to initialize.
    condition='''location.href.split('#')[0]===%s && document.readyState!=='loading' &&
        !!window.pmAccount && !document.body.classList.contains('account-locked') &&
        [...document.querySelectorAll('link[rel="stylesheet"]')].every(e=>!!e.sheet)''' % json.dumps(url)
    # Never retry actions, swallow UI assertions or accept a stale document.
    # Streaming/optional background requests need not finish for the app to work.
    try:
        run('wait','--fn',condition)
    except RuntimeError:
        diagnostic=run('eval', '''({url:location.href,ready:document.readyState,account:!!window.pmAccount,locked:document.body.classList.contains('account-locked'),styles:[...document.querySelectorAll('link[rel="stylesheet"]')].filter(e=>!e.sheet).map(e=>e.getAttribute('href'))})''')
        print('Navigation readiness diagnostic: '+json.dumps(diagnostic,ensure_ascii=False),flush=True)
        details=diagnostic.get('result') if isinstance(diagnostic,dict) else None
        if not isinstance(details,dict) or details.get('url')!='about:blank':
            raise
        # Chromium occasionally aborts its first cold navigation before any
        # document commits. Retry only this confirmed blank-page navigation,
        # never a form action or an ambiguous business write.
        run('open',url)
        run('wait','--fn',condition)
        recovered=True
    return {'navigation_timeout_recovered':recovered,'fresh_document_and_styles_required':True}
