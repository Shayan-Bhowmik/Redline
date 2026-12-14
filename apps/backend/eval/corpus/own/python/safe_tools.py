import ast
import json
import shlex
import subprocess

import requests
import yaml


def parse_literal(text):
    return ast.literal_eval(text)


def archive(name):
    subprocess.run(["tar", "czf", f"/backups/{name}.tgz", f"/data/{name}"], check=True)


def run_user_command(line):
    subprocess.run(shlex.split(line), shell=False, check=True)


def load_rules(path):
    with open(path) as handle:
        return yaml.safe_load(handle)


def fetch_status(url):
    return requests.get(url, verify="/etc/ssl/certs/internal-ca.pem", timeout=10).json()


def evaluate_model(model, batch):
    model.eval()
    return json.dumps(model(batch))
