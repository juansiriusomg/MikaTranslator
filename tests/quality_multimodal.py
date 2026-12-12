"""Run a bounded, offline MangaLMM OCR smoke test on generated signs."""

from __future__ import annotations

import argparse
import base64
from contextlib import closing, contextmanager
import hashlib
import http.client
from io import BytesIO
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
from threading import Event, Thread
from time import monotonic, sleep

import psutil
from PIL import Image, ImageDraw

from app.resources import MIB, OwnedJob, lower_priority
from tests.fixtures import japanese_font


ROOT = Path(__file__).resolve().parents[1]
WEIGHTS = (
    ('MangaLMM.i1-IQ3_XXS.gguf', 3_114_513_632, '7e3a1febce62708dc416e09278a077801f6d68830d084e02d701633ad8ff7756'),
    ('MangaLMM.mmproj-Q8_0.gguf', 853_119_744, '24f43da26996b54bf5764177a954e49b24ec38a53de34d8231764747b0dcd8d7'),
)
MIN_START_MIB = 7000
CRITICAL_MIB = 2150
PROMPT = 'Transcribe only the four printed digits on this sign.'


def _weights(directory):
    verified = []
    for name, size, digest in WEIGHTS:
        path = directory / name
        if path.stat().st_size != size:
            raise RuntimeError(f'El tamaño de {name} es distinto a la revisión evaluada.')
        with path.open('rb') as data:
            if hashlib.file_digest(data, 'sha256').hexdigest() != digest:
                raise RuntimeError(f'El SHA-256 de {name} es distinto a la revisión evaluada.')
        verified.append(path)
    return verified


def _signs():
    for digits in ('4173', '8296'):
        with Image.new('RGB', (336, 224), '#e7e7e7') as card, BytesIO() as buffer:
            panel = ImageDraw.Draw(card)
            panel.rounded_rectangle((20, 21, 316, 203), radius=14, fill='white', outline='black', width=4)
            panel.text((168, 68), '受付番号', anchor='mm', font=japanese_font(30), fill='black')
            panel.text((168, 137), digits, anchor='mm', font=japanese_font(76), fill='black')
            card.save(buffer, format='PNG')
            yield digits, 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode('ascii')



def _messages(image, style):
    media = {'type': 'image_url', 'image_url': {'url': image}}
    if style == 'manga-vqa':
        return [
            {'role': 'system', 'content': 'あなたは日本語の漫画に関する質問に答えるAIです。与えられた画像に基づいて質問に答えてください。'},
            {'role': 'user', 'content': [media, {'type': 'text', 'text': '札に書かれた4桁の番号は何ですか？数字だけ答えてください。'}]},
        ]
    return [{'role': 'user', 'content': [{'type': 'text', 'text': PROMPT}, media]}]


def _request(port, key, endpoint, payload=None, timeout=4):
    headers = {'Content-Type': 'application/json', 'Authorization': f'Bearer {key}'}
    body = None if payload is None else json.dumps(payload).encode('utf-8')
    with closing(http.client.HTTPConnection('127.0.0.1', port, timeout=timeout)) as connection:
        connection.request('GET' if body is None else 'POST', endpoint, body, headers)
        with connection.getresponse() as response:
            status = response.status
            raw = response.read(320 * 1024)
    return status, raw



@contextmanager
def _owned_server(command, executable, environment, log_path):
    creation = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
    with log_path.open('wb') as log, subprocess.Popen(
        command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
        cwd=executable.parent, env=environment, creationflags=creation,
    ) as child:
        job = None
        try:
            job = OwnedJob(child.pid)
            yield child
        finally:
            if job is not None:
                job.close()
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()


def probe(directory, style):
    model, projector = _weights(directory)
    images = list(_signs())
    initial = psutil.virtual_memory().available // MIB
    if initial < MIN_START_MIB:
        raise RuntimeError(f'Hay {initial} MiB de RAM libre y la prueba requiere {MIN_START_MIB} MiB.')
    executable = ROOT / '.runtime/llama-cpu/llama-server.exe'
    with socket.socket() as port_probe:
        port_probe.bind(('127.0.0.1', 0))
        port = port_probe.getsockname()[1]
    key = secrets.token_urlsafe(24)
    command = [
        str(executable), '--offline', '--host', '127.0.0.1', '--port', str(port), '--api-key', key,
        '--no-webui', '--no-agent', '--no-warmup', '--reasoning', 'off', '--no-context-shift', '--jinja',
        '--alias', 'mika-vision-smoke',
        '-m', str(model), '--mmproj', str(projector), '--no-mmproj-offload', '--image-max-tokens', '256',
        '-t', '2', '-tb', '2', '-c', '1024', '-b', '256', '-ub', '128', '-ngl', '0', '-np', '1', '-cram', '0',
    ]
    environment = {name: value for name, value in os.environ.items()
                   if not name.upper().startswith(('LLAMA_', 'GGML_', 'HF_')) and not name.upper().endswith('_PROXY')}
    started = monotonic()
    report = {'initial_ram_mib': initial, 'minimum_ram_mib': initial, 'peak_child_rss_mib': 0,
              'threads': 2, 'context_tokens': 1024, 'prompt_style': style, 'cases': []}
    stop = Event()
    aborted = []
    log_path = directory / ('engine-smoke-vqa.log' if style == 'manga-vqa' else 'engine-smoke.log')
    with _owned_server(command, executable, environment, log_path) as child:
        process = psutil.Process(child.pid)

        def monitor():
            while not stop.wait(.20):
                try:
                    resident = process.memory_info().rss // MIB
                except psutil.NoSuchProcess:
                    return
                available = psutil.virtual_memory().available // MIB
                report['peak_child_rss_mib'] = max(report['peak_child_rss_mib'], resident)
                report['minimum_ram_mib'] = min(report['minimum_ram_mib'], available)
                if available < CRITICAL_MIB or monotonic() - started > 220:
                    aborted.append(f'RAM libre {available} MiB.' if available < CRITICAL_MIB else 'Tiempo límite: 220 s.')
                    try:
                        child.terminate()
                    except OSError:
                        pass
                    return

        watchdog = Thread(target=monitor, name='Mika multimodal smoke resources', daemon=True)
        watchdog.start()
        try:
            while True:
                if aborted or child.poll() is not None or monotonic() - started >= 85:
                    raise RuntimeError(aborted[0] if aborted else f'El modelo no abrió. Código {child.poll()}.')
                try:
                    status, _ = _request(port, key, '/health')
                    if status == 200:
                        break
                except (OSError, http.client.HTTPException):
                    pass
                sleep(.25)
            report['load_s'] = round(monotonic() - started, 2)
            print(f'MangaLMM disponible en {report["load_s"]} s.', flush=True)
            for expected, image in images:
                stamp = monotonic()
                payload = {'model': 'mika-vision-smoke', 'messages': _messages(image, style),
                           'temperature': 0, 'seed': 42, 'max_tokens': 24, 'stream': False, 'cache_prompt': False}
                status, raw = _request(port, key, '/v1/chat/completions', payload, timeout=75)
                if status != 200:
                    raise RuntimeError(f'El servidor multimodal respondió HTTP {status}.')
                response = json.loads(raw)
                choice = response['choices'][0]
                answer = choice['message']['content']
                digits = re.findall(r'(?<!\d)\d{4}(?!\d)', answer or '')
                row = {'expected': expected, 'answer': answer, 'correct': digits == [expected],
                       'seconds': round(monotonic() - stamp, 2), 'usage': response.get('usage', {}),
                       'finish_reason': choice.get('finish_reason')}
                report['cases'].append(row)
                print(row, flush=True)
        except (OSError, http.client.HTTPException, ValueError, RuntimeError, KeyError, IndexError) as error:
            report['error'] = aborted[0] if aborted else str(error)
        finally:
            stop.set()
            watchdog.join()
    report['elapsed_s'] = round(monotonic() - started, 2)
    report['pass'] = len(report['cases']) == len(images) and all(case['correct'] for case in report['cases'])
    report['engine_log'] = str(log_path)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--assets', type=Path, default=ROOT / '.data/diagnostico/mangalmm')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--prompt-style', choices=('numeric', 'manga-vqa'), default='manga-vqa')
    args = parser.parse_args()
    lower_priority()
    report = probe(args.assets.resolve(), args.prompt_style)
    serialized = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized + '\n', encoding='utf-8')
    print(serialized)
    if not report['pass']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
