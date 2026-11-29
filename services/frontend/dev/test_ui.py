"""Browser test of the Task #8 dashboard (Playwright + Chromium).

Start a fresh mock first:  python services/frontend/dev/mock_api.py
Then:                      python services/frontend/dev/test_ui.py [http://127.0.0.1:8090]
It expects the fresh mock's state (online sensor, no profiles yet); for the real stack use the manual checklist in the README.
Requires: pip install playwright && playwright install chromium
"""
import os, re, sys
from pathlib import Path
OUT = Path(__file__).resolve().parent
TOKEN = os.environ.get('DS_TOKEN', 'demo-token')
from playwright.sync_api import sync_playwright, expect

BASE = sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:8090'
errors = []
with sync_playwright() as p:
    b = p.chromium.launch(executable_path=os.environ.get('CHROME') or None)
    page = b.new_page(viewport={'width': 1366, 'height': 900}, locale='en-GB', timezone_id='Europe/Warsaw')
    page.on('console', lambda m: m.type == 'error' and errors.append(m.text))
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.goto(BASE)
    expect(page.locator('#login-view')).to_be_visible()
    page.fill('#token', 'wrong')
    page.get_by_role('button', name='Sign in').click()
    expect(page.locator('#login-error')).to_contain_text('not accepted')
    print('PASS: wrong token rejected')
    page.fill('#token', TOKEN); page.get_by_role('button', name='Sign in').click()
    expect(page.locator('#app-view')).to_be_visible()
    expect(page.locator('#device-status')).to_have_text('Sensor online')
    expect(page.locator('.metric')).to_have_count(3)
    expect(page.locator('.chart svg path.line')).to_have_count(3)
    d = page.locator('.chart svg path.line').first.get_attribute('d')
    assert d.count('M') >= 2, 'outage gap should break the line'
    print('PASS: status, 3 current readings, 3 charts with a visible gap; meta:', page.inner_text('#history-meta'))
    expect(page.locator('#alerts')).to_contain_text('Activate a profile')
    # create profile; light range deliberately impossible so alerts fire
    page.click('#new-profile')
    page.fill('#pf-name', 'Sketching')
    vals = {'illuminance_lux.min': '300', 'illuminance_lux.max': '750', 'temperature_c.min': '24', 'temperature_c.max': '20',
            'humidity_percent.min': '40', 'humidity_percent.max': '60'}
    for k, v in vals.items(): page.fill(f'[name="{k}"]', v)
    page.click('#profile-save')
    expect(page.locator('#profile-error')).to_contain_text('Temperature: minimum must be lower')
    page.fill('[name="temperature_c.min"]', '20'); page.fill('[name="temperature_c.max"]', '24')
    page.click('#profile-save')
    expect(page.locator('[data-profile="Sketching"]')).to_be_visible()
    print('PASS: client validation, profile created')
    page.click('#new-profile'); page.fill('#pf-name', 'Sketching')
    for k, v in vals.items(): page.fill(f'[name="{k}"]', v)
    page.fill('[name="temperature_c.min"]', '20'); page.fill('[name="temperature_c.max"]', '24')
    page.click('#profile-save')
    expect(page.locator('#profile-error')).to_contain_text('already exists')
    page.click('#profile-cancel')
    print('PASS: duplicate name -> 409 shown')
    page.click('#new-profile'); page.fill('#pf-name', 'Late evening review')
    for k, v in {'illuminance_lux.min': '900', 'illuminance_lux.max': '1500', 'temperature_c.min': '19',
                 'temperature_c.max': '23', 'humidity_percent.min': '35', 'humidity_percent.max': '55'}.items():
        page.fill(f'[name="{k}"]', v)
    page.click('#profile-save')
    card = page.locator('[data-profile="Sketching"]')
    card.get_by_role('button', name='Activate').click()
    expect(card.locator('.pill')).to_have_text('Active')
    expect(page.locator('#active-summary')).to_contain_text('Sketching')
    expect(page.locator('.metric .pill').first).to_have_text(re.compile('In range|Too low|Too high'))
    print('PASS: activation; readings compared:', [t for t in page.locator('.metric .pill').all_inner_texts()])
    page.locator('[data-profile="Late evening review"]').get_by_role('button', name='Activate').click()
    expect(page.locator('[data-profile="Late evening review"] .pill')).to_have_text('Active')
    expect(page.locator('[data-profile="Sketching"] .pill')).to_have_count(0)
    print('PASS: switching profile keeps exactly one active')
    page.screenshot(path=str(OUT / 'check-desktop.png'), full_page=True)
    # edit
    page.locator('[data-profile="Sketching"]').get_by_role('button', name='Edit').click()
    expect(page.locator('#pf-name')).to_have_value('Sketching')
    page.fill('[name="humidity_percent.max"]', '65'); page.click('#profile-save')
    expect(page.locator('[data-profile="Sketching"]')).to_contain_text('40–65 %')
    print('PASS: edit profile')
    page.on('dialog', lambda dlg: dlg.accept())
    page.locator('[data-profile="Sketching"]').get_by_role('button', name='Delete').click()
    expect(page.locator('[data-profile="Sketching"]')).to_have_count(0)
    print('PASS: delete profile')
    page.locator('[data-profile="Late evening review"]').get_by_role('button', name='Deactivate').click()
    expect(page.locator('#active-summary')).to_contain_text('No active profile')
    print('PASS: deactivate')
    m = b.new_page(viewport={'width': 390, 'height': 844}, locale='en-GB', timezone_id='Europe/Warsaw')
    m.goto(BASE); m.fill('#token', TOKEN); m.get_by_role('button', name='Sign in').click()
    expect(m.locator('.metric')).to_have_count(3)
    m.locator('[data-profile="Late evening review"]').get_by_role('button', name='Activate').click()
    expect(m.locator('[data-profile="Late evening review"] .pill')).to_have_text('Active')
    m.screenshot(path=str(OUT / 'check-mobile.png'), full_page=True)
    page.click('#logout'); expect(page.locator('#login-view')).to_be_visible()
    print('PASS: sign out')
    b.close()
print('console errors:', errors)
assert not [e for e in errors if 'status of 401' not in e and 'status of 409' not in e], errors
print('ALL UI CHECKS PASSED')
