import sys, json, time
from pathlib import Path
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

out = Path('/data/diagnostics')
start = time.monotonic()
options = webdriver.ChromeOptions()
options.binary_location = '/usr/bin/chromium'
options.add_argument('--user-data-dir=' + sys.argv[2])
options.add_argument('--lang=es-ES')
options.add_argument('--window-size=1280,900')
options.set_capability('goog:loggingPrefs', {'browser': 'ALL'})
driver = webdriver.Chrome(service=Service('/usr/bin/chromedriver'), options=options)
report = {'pages': [], 'status': 'error'}
def save(name, data):
    tmp = out / (name + '.tmp')
    tmp.write_text(data, encoding='utf-8')
    tmp.replace(out / name)
def inspect(depth=0):
    body = driver.find_element(By.TAG_NAME, 'body').text
    if any(x in body.lower() for x in ('captcha','access denied','verify you are human','just a moment','403 forbidden','verifica que eres humano')):
        raise RuntimeError('Posible bloqueo de acceso; detenido.')
    frames = driver.find_elements(By.CSS_SELECTOR, 'iframe,frame')
    page = {'depth': depth, 'text': body[:20000], 'links': [], 'tables': [], 'forms': [], 'frames': []}
    report['pages'].append(page)
    for a in driver.find_elements(By.CSS_SELECTOR, 'a[href]')[:200]:
        page['links'].append({'text': a.text, 'url': a.get_attribute('href')})
    for table in driver.find_elements(By.TAG_NAME, 'table')[:30]:
        page['tables'].append([[c.text for c in r.find_elements(By.XPATH,'./th|./td')] for r in table.find_elements(By.TAG_NAME,'tr')[:500]])
    for form in driver.find_elements(By.TAG_NAME,'form')[:30]:
        page['forms'].append({'action':form.get_attribute('action'),'method':form.get_attribute('method'),'controls':[{'name':e.get_attribute('name'),'type':e.get_attribute('type')} for e in form.find_elements(By.CSS_SELECTOR,'input,select,button')]})
    for frame in frames[:10]:
        page['frames'].append(frame.get_attribute('src'))
    if depth < 2:
        for frame in frames[:10]:
            if len(report['pages']) >= 20:
                break
            driver.switch_to.frame(frame)
            try:
                inspect(depth+1)
            finally:
                driver.switch_to.parent_frame()
try:
    driver.set_page_load_timeout(60)
    driver.get(sys.argv[1])
    WebDriverWait(driver, 20).until(lambda d: d.find_element(By.TAG_NAME,'body').is_displayed())
    for _ in range(30):
        body = driver.find_element(By.TAG_NAME,'body').text.lower()
        if any(x in body for x in ('captcha','access denied','verify you are human','just a moment','403 forbidden','verifica que eres humano')):
            raise RuntimeError('Posible bloqueo de acceso; detenido.')
        if body.strip() or driver.find_elements(By.CSS_SELECTOR,'iframe,frame,a[href]'):
            break
        time.sleep(1)
    report.update(title=driver.title,url=driver.current_url)
    inspect()
    if 'liga=' in sys.argv[1]:
        candidates = driver.find_elements(By.XPATH, "//*[normalize-space(text())='FIXTURES AND RESULTS' or normalize-space(text())='Calendario y resultados']")
        visible = [e for e in candidates if e.is_displayed()]
        if not visible:
            raise RuntimeError('No se encontró el menú de calendario.')
        before = driver.find_element(By.TAG_NAME,'body').text
        visible[0].click()
        WebDriverWait(driver, 30).until(lambda d: d.find_element(By.TAG_NAME,'body').text != before)
        time.sleep(3)
        report['overview_pages'] = report['pages']
        report['pages'] = []
        inspect()
        report['calendar_url'] = driver.current_url
        report['calendar_controls'] = [
            {'tag':e.tag_name,'text':e.text[:500],'id':e.get_attribute('id'),'class':e.get_attribute('class'),'title':e.get_attribute('title'),'options':[{'text':o.text,'value':o.get_attribute('value')} for o in e.find_elements(By.TAG_NAME,'option')]}
            for e in driver.find_elements(By.CSS_SELECTOR,'select,button,[role=tab],[role=button]')[:150] if e.is_displayed()
        ]
    report['status']='diagnostic_complete'
except Exception as exc:
    report['error']=str(exc)
finally:
    try:
        driver.switch_to.default_content()
        save('page.html',driver.page_source)
        driver.save_screenshot(str(out/'screen.png'))
        report['browser_logs']=driver.get_log('browser')
    except Exception as exc:
        report['capture_error']=str(exc)
    report['seconds']=round(time.monotonic()-start,2)
    save('report.json',json.dumps(report,ensure_ascii=False,indent=2))
    print('Diagnóstico:',report['status'],'páginas:',len(report['pages']),'segundos:',report['seconds'])
    driver.quit()
sys.exit(0 if report['status']=='diagnostic_complete' else 1)
