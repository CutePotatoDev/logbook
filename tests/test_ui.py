"""End-to-end tests in system Chromium (headless). Screenshots go to tests/artifacts/."""
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
ART = ROOT / "tests" / "artifacts"


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    env = {**os.environ, "LOGBOOK_DB": str(tmp_path_factory.mktemp("db") / "ui.db")}
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)],
                         cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), 0.1).close(); break
        except OSError:
            time.sleep(0.1)
    yield url
    p.terminate(); p.wait()


@pytest.fixture(scope="module")
def page(server):
    ART.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path="/usr/bin/chromium")
        pg = b.new_page(viewport={"width": 1400, "height": 820})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(f"{server}/#log")
        yield pg
        assert not errors, errors
        b.close()


def test_first_run_creates_logbook(page):
    dlg = page.locator("#settingsDialog")
    expect(dlg).to_be_visible()
    expect(dlg.locator("input[name=callsign]")).to_have_value("LY7LS")
    dlg.locator("input[name=my_gridsquare]").fill("KO24pq")
    page.screenshot(path=ART / "01-first-run.png")
    page.click("#lbSave")
    expect(dlg).to_be_hidden()
    expect(page.locator("#stationCall")).to_have_text("LY7LS")
    expect(page.locator("#lbName")).to_have_text("Home station")
    expect(page.locator("#emptyState")).to_contain_text("This logbook is empty")


def log(page, call, freq, mode, time_on, name=""):
    page.fill("#quickCall", call)
    page.press("#quickCall", "Enter")
    f = page.locator("#qsoForm")
    expect(f.locator("input[name=call]")).to_have_value(call.upper())
    f.locator("input[name=freq]").fill(freq)
    f.locator("select[name=mode]").select_option(mode)
    f.locator("input[name=time_on]").fill(time_on)
    if name:
        f.locator("input[name=name]").fill(name)
    page.click("#qsoSave")
    expect(page.locator("#qsoDialog")).to_be_hidden()


def test_add_qsos(page):
    log(page, "dl1abc", "14.074", "FT8", "10:01", "Hans")
    f = page.locator("#qsoForm")
    # band auto-follows frequency, RST follows mode
    page.fill("#quickCall", "SP9XYZ"); page.press("#quickCall", "Enter")
    f.locator("input[name=freq]").fill("7.012")
    expect(f.locator("select[name=band]")).to_have_value("40m")
    f.locator("select[name=mode]").select_option("CW")
    expect(f.locator("input[name=rst_sent]")).to_have_value("599")
    f.locator("input[name=time_on]").fill("10:05")
    page.click("#qsoSave")
    log(page, "OH2BH", "21.250", "SSB", "10:09", "Martti")
    expect(page.locator("#logBody tr")).to_have_count(3)
    expect(page.locator("#logBody tr").first.locator(".call")).to_have_text("OH2BH")
    expect(page.locator("#qsoCount")).to_have_text("3 QSOs")
    ft8 = page.locator("#logBody tr", has_text="DL1ABC")
    expect(ft8.locator("td").nth(7)).to_have_text("-10")        # RST followed mode
    expect(page.locator("#selectionBar")).to_be_hidden()
    page.screenshot(path=ART / "02-list.png")


def test_dupe_warning(page):
    page.fill("#quickCall", "DL1ABC"); page.press("#quickCall", "Enter")
    f = page.locator("#qsoForm")
    f.locator("input[name=freq]").fill("14.074")
    f.locator("select[name=mode]").select_option("FT8")
    f.locator("input[name=time_on]").fill("10:01")
    page.click("#qsoSave")
    expect(page.locator("#qsoError")).to_contain_text("already in the log")
    expect(page.locator("#qsoSave")).to_have_text("Save anyway")
    page.screenshot(path=ART / "03-dupe.png")
    page.click("#qsoDialog [data-close] >> nth=1")


def test_validation_message(page):
    page.fill("#quickCall", "G3ABC"); page.press("#quickCall", "Enter")
    page.locator("#qsoForm input[name=freq]").fill("13.5")
    page.click("#qsoSave")
    expect(page.locator("#qsoError")).to_contain_text("band")
    expect(page.locator("#qsoForm select[name=band]")).to_have_value("")
    page.keyboard.press("Escape")


def test_filter_sort_edit_delete(page):
    page.select_option("#fBand", "20m")
    expect(page.locator("#logBody tr")).to_have_count(1)
    page.click("#fClear")
    page.click("th[data-sort=call]")
    expect(page.locator("#logBody tr").first.locator(".call")).to_have_text("DL1ABC")
    page.fill("#fSearch", "martti")
    expect(page.locator("#logBody tr")).to_have_count(1)
    page.click("#fClear")

    page.locator("#logBody tr", has_text="SP9XYZ").dblclick()
    expect(page.locator("#qsoTitle")).to_have_text("QSO with SP9XYZ")
    page.click("#qsoDialog .tabs button[data-tab=station]")
    expect(page.locator("#qsoForm input[name=my_gridsquare]")).to_have_value("KO24pq")
    page.screenshot(path=ART / "04-edit-station.png")
    page.click("#qsoDialog .tabs button[data-tab=contact]")
    page.locator("#qsoForm input[name=name]").fill("Jan")
    page.click("#qsoSave")
    expect(page.locator("#logBody tr", has_text="SP9XYZ")).to_contain_text("Jan")

    page.once("dialog", lambda d: d.accept())
    page.locator("#logBody tr", has_text="SP9XYZ").locator("input").check()
    page.click("#deleteSelected")
    expect(page.locator("#logBody tr")).to_have_count(2)
    expect(page.locator("#qsoCount")).to_have_text("2 QSOs")


def test_overview(page, server):
    page.goto(f"{server}/#overview")
    expect(page.locator("#logTable")).to_be_hidden()
    expect(page.locator(".ov-figures")).to_contain_text("2QSOs")
    expect(page.locator(".hrow[data-filter=band]")).to_have_count(2)
    # a band row opens the log filtered to that band
    page.locator(".hrow[data-filter=band][data-value='15m']").click()
    expect(page.locator("#logTable")).to_be_visible()
    expect(page.locator("#fBand")).to_have_value("15m")
    expect(page.locator("#logBody tr")).to_have_count(1)
    assert page.url.endswith("#log")
    page.click("#fClear")
    # recent QSO opens the editor
    page.click("#viewTabs button[data-view=overview]")
    page.locator(".recent li").first.click()
    expect(page.locator("#qsoDialog")).to_be_visible()
    page.keyboard.press("Escape")


def test_import_export_dialog(page, server, tmp_path):
    from tests.test_adif import SAMPLE
    f = tmp_path / "log.adi"
    f.write_text(SAMPLE, encoding="utf-8")
    page.goto(f"{server}/#log")
    page.click("#openSettings")
    expect(page.locator("#settingsDialog")).to_be_visible()
    page.click("#settingsTabs button[data-tab=import]")
    page.set_input_files("#adifFile", str(f))
    res = page.locator("#importResult")
    expect(res).to_contain_text("4 QSOs in log.adi: 2 new")
    expect(res.locator(".errors li")).to_have_count(2)
    page.screenshot(path=ART / "05-import-check.png")
    page.click("#doImport")
    expect(res).to_contain_text("Imported 2 QSOs")
    page.click("#settingsTabs button[data-tab=backups]")
    expect(page.locator("#backupList li").first).to_contain_text("before import")
    # QRZ upload: download then mark
    page.click("#settingsTabs button[data-tab=export]")
    with page.expect_download() as dl:
        page.click("#qrzDownload")
    assert dl.value.suggested_filename.startswith("LY7LS-qrz-")
    expect(page.locator("#qrzMark")).to_be_enabled()
    page.click("#qrzMark")
    expect(page.locator("#qrzState")).to_have_text("None, all uploaded")
    page.screenshot(path=ART / "06-io-done.png")
    page.keyboard.press("Escape")
    # filtered export link carries the filter
    page.select_option("#fBand", "20m")
    expect(page.locator("#exportShownAdi")).to_have_attribute("href", re.compile(r"export\.adi\?band=20m"))


def test_delete_logbook(page, server):
    page.goto(f"{server}/#log")
    page.click("#openSettings")
    expect(page.locator("#settingsTabs button")).to_have_count(5)
    page.once("dialog", lambda d: d.accept())
    page.click("#lbDelete")
    expect(page.locator("#settingsDialog")).to_be_visible()    # no logbook left -> create dialog
    expect(page.locator("#settingsTitle")).to_have_text("New logbook")
    expect(page.locator("#settingsTabs button:visible")).to_have_count(1)   # only the Logbook tab


def test_qsl_card_states(page, server):
    page.goto(f"{server}/#log")
    expect(page.locator("#settingsDialog")).to_be_visible()  # previous test deleted the logbook
    page.locator("#lbForm input[name=name]").fill("Home station")
    page.click("#lbSave")
    page.click("#fClear")
    page.fill("#quickCall", "LY2AA"); page.press("#quickCall", "Enter")
    page.locator("#qsoForm input[name=freq]").fill("7.012")
    page.click("#qsoDialog .tabs button[data-tab=qsl]")
    sel = page.locator("#qsoForm select[name=qsl_sent]")
    assert sel.locator("option").all_inner_texts() == ["No", "Yes", "Not want"]
    expect(sel).to_have_value("N")
    sel.select_option("I")
    page.click("#qsoSave")
    page.locator("#logBody tr", has_text="LY2AA").dblclick()
    page.click("#qsoDialog .tabs button[data-tab=qsl]")
    expect(page.locator("#qsoForm select[name=qsl_sent]")).to_have_value("I")
    page.keyboard.press("Escape")


def test_call_info_in_editor(page):
    page.fill("#quickCall", "ly2aa"); page.press("#quickCall", "Enter")
    info = page.locator("#callInfo")
    expect(info).to_contain_text("Lithuania")
    expect(info.locator("tr")).to_have_count(1)                # LY2AA logged in the previous test
    f = page.locator("#qsoForm")
    f.locator("input[name=call]").fill("OK1ABC")
    expect(info).to_contain_text("Czech Republic")
    expect(info).to_contain_text("First QSO with OK1ABC")
    expect(f.locator("input[name=country]")).to_have_value("Czech Republic")
    page.screenshot(path=ART / "07-callinfo.png")
    f.locator("input[name=freq]").fill("7.020")
    page.click("#qsoSave")
    expect(page.locator("#logBody tr", has_text="OK1ABC")).to_contain_text("Czech Republic")


def test_map_tab(page, server):
    page.route("https://tile.openstreetmap.org/**", lambda r: r.abort())   # tests stay off OSM's servers
    page.goto(f"{server}/#map")
    expect(page.locator("#mapView")).to_be_visible()
    expect(page.locator("#leafletMap.leaflet-container")).to_be_visible()
    expect(page.locator("#leafletMap path.spot")).to_have_count(2)        # LY2AA, OK1ABC placed by country
    expect(page.locator(".leaflet-control-container #mapPanel #mBand")).to_be_visible()   # settings on the map
    expect(page.locator(".leaflet-control-container #mapCount")).to_have_text("2 QSOs")
    expect(page.locator(".leaflet-control-attribution")).to_contain_text("OpenStreetMap")
    z = page.evaluate("map.lf.getZoom()")
    page.click(".leaflet-control-zoom-in")
    page.wait_for_function(f"map.lf.getZoom() > {z}")
    page.screenshot(path=ART / "08-map.png")
    # Maidenhead grid: whole grid when switched on, detail follows the zoom
    expect(page.locator(".mh-grid")).to_have_count(0)
    page.check("#mGrids")
    expect(page.locator(".mh-grid canvas").first).to_be_attached()
    assert page.evaluate("[mhName(9, 13, 0), mhName(92, 134, 1), mhName(2463, 3472, 2)]") \
        == ["JN", "JN24", "KO24pq"]
    assert page.evaluate("[mhLevel(2), mhLevel(5), mhLevel(10), mhLevel(16)]") == [0, 1, 2, 2]   # no 8-character level
    page.uncheck("#mGrids")
    expect(page.locator(".mh-grid")).to_have_count(0)
    page.locator("#leafletMap path.spot").first.dispatch_event("click")       # popup first, then the log
    expect(page.locator(".spot-pop")).to_contain_text("1 QSO")
    page.click(".spot-pop .link")
    expect(page.locator("#logTable")).to_be_visible()
    expect(page.locator("#logBody tr")).to_have_count(1)
    page.unroute("https://tile.openstreetmap.org/**")


def test_date_format(page, server):
    page.goto(f"{server}/#log")
    page.click("#fClear")
    f = page.locator("#fFrom")
    expect(f).to_have_attribute("placeholder", "YYYY-MM-DD")
    f.press_sequentially("20000220")
    expect(f).to_have_value("2000-02-20")
    page.fill("#quickCall", "LY3BB"); page.press("#quickCall", "Enter")
    expect(page.locator("#qsoForm input[name=qso_date]")).to_have_value(re.compile(r"^\d{4}-\d{2}-\d{2}$"))
    page.keyboard.press("Escape")


def test_country_flags(page, server):
    page.goto(f"{server}/#log")
    page.click("#fClear")
    cell = page.locator("#logBody tr", has_text="OK1ABC").locator("img.flag")
    expect(cell).to_have_attribute("src", "/static/flags/cz.svg")           # Czech Republic, DXCC name
    assert page.evaluate("FLAGS['European Russia'] === 'ru' && FLAGS['England'] === 'gb-eng'")


def test_git_backup_settings(page, server, tmp_path):
    import subprocess
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    page.goto(f"{server}/#log")
    page.click("#openSettings")
    page.click("#settingsTabs button[data-tab=backups]")
    expect(page.locator("#gitStatus")).to_have_text("Off")
    expect(page.locator("#gitRun")).to_be_disabled()
    f = page.locator("#gitForm")
    # access key made on the page; the deploy key link opens the repository's page for it
    expect(page.locator("#gitKeyHave")).to_be_hidden()
    page.click("#gitKeyNew")
    expect(page.locator("#gitKey")).to_have_value(re.compile(r"^ssh-ed25519 \S+ logbook-backup$"))
    f.locator("input[name=remote]").fill("LY7LS/logbook-backup")
    expect(page.locator("#gitKeyLink")).to_have_attribute("href", "https://github.com/LY7LS/logbook-backup/settings/keys/new")
    page.click("#gitKeyCopy")
    expect(page.locator("#toast")).to_contain_text("copied")
    # switched on without a repository: told what is missing
    f.locator("input[name=enabled]").check()
    f.locator("input[name=remote]").fill("")
    page.click("#gitSave")
    expect(page.locator("#gitError")).to_contain_text("Repository")
    expect(f.locator("input[name=remote]")).to_have_attribute("aria-invalid", "true")
    f.locator("input[name=remote]").fill(str(remote))           # a local bare repository stands in for GitHub
    page.click("#gitSave")
    expect(page.locator("#gitStatus")).to_contain_text("Sent")
    expect(page.locator("#gitStatus .dot.ok")).to_have_count(1)
    expect(page.locator("#gitRun")).to_be_enabled()
    page.screenshot(path=ART / "09-git-backup.png")
    page.click("#gitRun")
    expect(page.locator("#toast")).to_contain_text("Nothing new")
    page.click("#settingsTabs button[data-tab=export]")
    page.screenshot(path=ART / "10-settings-export.png")
    page.keyboard.press("Escape")


def test_one_line_entry_and_keyboard_flow(page, server):
    page.goto(f"{server}/#log")
    page.fill("#quickCall", "ly3xx 14.074 ft8 -07 -15 petras @siauliai")
    page.press("#quickCall", "Enter")
    expect(page.locator("#toast")).to_contain_text("Logged LY3XX")
    expect(page.locator("#quickCall")).to_have_value("")
    expect(page.locator("#logBody tr", has_text="LY3XX")).to_contain_text("Petras")
    page.fill("#quickCall", "ly3xx 14.074 ft8")                              # same minute: dupe
    page.press("#quickCall", "Enter")
    expect(page.locator("#toast")).to_contain_text("press Enter again")
    page.press("#quickCall", "Enter")
    expect(page.locator("#toast")).to_contain_text("Logged LY3XX")
    # form: Enter walks the fields (date, time, band, date off, time off skipped), last Enter saves
    page.fill("#quickCall", "")
    page.press("#quickCall", "Enter")
    f = page.locator("#qsoForm")
    f.locator("input[name=call]").fill("dl2zz")
    order = []
    for _ in range(4):
        page.keyboard.press("Enter")
        order.append(page.evaluate("document.activeElement.name"))
    assert order == ["freq", "mode", "rst_sent", "rst_rcvd"], order
    f.locator("input[name=freq]").fill("7.030")
    f.locator("select[name=mode]").select_option("CW")
    f.locator("input[name=notes]").focus()
    page.keyboard.press("Enter")                                             # last field: save
    expect(page.locator("#qsoDialog")).to_be_hidden()
    expect(page.locator("#logBody tr", has_text="DL2ZZ")).to_have_count(1)


def test_temporary_logbook_switch_and_merge(page, server):
    page.goto(f"{server}/#log")
    page.click("#lbName")                                                    # header name opens Logbooks
    expect(page.locator("#lbList li")).to_have_count(1)
    expect(page.locator("#lbMergeRow")).to_be_hidden()                       # the primary is not merged
    page.click("#lbNew")
    f = page.locator("#lbForm")
    f.locator("input[name=name]").fill("POTA LY-0001")
    f.locator("input[name=callsign]").fill("LY7LS/P")
    page.click("#lbSave")
    expect(page.locator("#lbName")).to_have_text("POTA LY-0001")
    expect(page.locator("#lbName")).to_have_class(re.compile("temp"))
    expect(page.locator("#logBody tr")).to_have_count(0)
    page.fill("#quickCall", "dl7zz 14.074 ft8")
    page.press("#quickCall", "Enter")
    expect(page.locator("#logBody tr")).to_have_count(1)
    page.click("#lbName")
    expect(page.locator("#lbList li")).to_have_count(2)
    expect(page.locator("#lbMergeRow")).to_be_visible()
    page.screenshot(path=ART / "11-logbooks.png")
    page.once("dialog", lambda d: d.accept())
    page.click("#lbMerge")
    expect(page.locator("#toast")).to_contain_text("1 QSOs moved")
    expect(page.locator("#lbName")).not_to_have_class(re.compile("temp"))
    expect(page.locator("#lbList li")).to_have_count(1)


def test_online_services_switched_on_in_settings(page, server):
    page.goto(f"{server}/#spots")
    page.reload()                                                            # off: opens the overview instead
    expect(page.locator("#viewTabs [data-view=spots]")).to_be_hidden()
    expect(page.locator("#viewTabs [data-view=heard]")).to_be_hidden()
    expect(page.locator("#viewTabs [data-view=overview]")).to_have_attribute("aria-selected", "true")
    page.click("#openSettings")
    page.click("#settingsTabs button[data-tab=online]")
    page.check("[data-pref-switch=heard]")
    expect(page.locator("#toast")).to_contain_text("Heard tab and map layer switched on")
    expect(page.locator("#viewTabs [data-view=heard]")).to_be_visible()
    expect(page.locator("#viewTabs [data-view=spots]")).to_be_hidden()
    page.uncheck("[data-pref-switch=heard]")
    expect(page.locator("#viewTabs [data-view=heard]")).to_be_hidden()


def test_log_columns_chosen(page, server):
    page.goto(f"{server}/#log")
    page.reload()
    head = page.locator("#logHead")
    expect(head).to_contain_text("QRZ")                                       # on by default
    expect(head).not_to_contain_text("IOTA")
    page.click("#colPick summary")
    page.locator("#colMenu label", has_text="IOTA").locator("input").check()
    page.locator("#colMenu label", has_text="QRZ").locator("input").uncheck()
    expect(head).to_contain_text("IOTA")
    expect(head).not_to_contain_text("QRZ")
    page.reload()                                                            # kept in this browser
    expect(head).to_contain_text("IOTA")
    page.click("#colPick summary")
    page.click("#colMenu .reset")
    expect(head).to_contain_text("QRZ")
    expect(head).not_to_contain_text("IOTA")
