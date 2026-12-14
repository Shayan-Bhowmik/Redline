import ssl
import subprocess

import requests
import yaml
from flask import request


def calculate():
    expression = request.args["expr"]
    return str(eval(expression))


def archive(name):
    subprocess.run(f"tar czf /backups/{name}.tgz /data/{name}", shell=True, check=True)


def load_rules(path):
    with open(path) as handle:
        return yaml.load(handle, Loader=yaml.Loader)


def fetch_status(url):
    session = requests.Session()
    return session.get(url, verify=False, timeout=10).json()


def insecure_context():
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context
