import sys
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

options = webdriver.ChromeOptions()
options.binary_location = '/usr/bin/chromium'
options.add_argument('--user-data-dir=' + sys.argv[2])
options.add_argument('--lang=es-ES')
options.add_argument('--window-size=1280,900')
driver = webdriver.Chrome(service=Service('/usr/bin/chromedriver'), options=options)
try:
    driver.set_page_load_timeout(60)
    driver.get(sys.argv[1])
    WebDriverWait(driver, 20).until(lambda d: d.find_element(By.TAG_NAME, 'body').is_displayed())
    body = driver.find_element(By.TAG_NAME, 'body').text.lower()
    if any(x in body for x in ('captcha', 'access denied', 'verify you are human', 'just a moment', '403 forbidden', 'verifica que eres humano')):
        raise RuntimeError('Posible protección de acceso; se detiene la ejecución.')
    tables = driver.find_elements(By.TAG_NAME, 'table')
    print('Título:', driver.title, '| Tablas:', len(tables))
    if not tables:
        raise RuntimeError('No se encontraron tablas; revisar manualmente.')
finally:
    driver.quit()
