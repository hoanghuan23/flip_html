"""Check a running backend over HTTP without starting AI jobs."""

import argparse
import base64
import hashlib
import io
import json
import os
import re
import uuid

import httpx
from PIL import Image


class SmokeFailure(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise SmokeFailure(message)


def expect(response, status):
    request = response.request
    require(response.status_code == status,
            f'{request.method} {request.url.path}: expected HTTP {status}, got {response.status_code}')
    return response


def check_project_events(client, project_id):
    path = f'/api/projects/{project_id}/events'
    with client.stream('GET', path) as response:
        expect(response, 200)
        require(response.headers.get('content-type', '').startswith('text/event-stream'),
                f'{path}: expected an SSE stream')
        lines = response.iter_lines()
        require(next(lines, '') == 'event: state', f'{path}: missing initial state event')
        line = next(lines, '')
        require(line.startswith('data: '), f'{path}: missing event data')
        require(json.loads(line[6:]).get('projectId') == project_id, f'{path}: unexpected project ID')


def smoke(client, storage):
    health = expect(client.get('/api/health'), 200).json()
    require(health.get('ready') is True, f"Render tools are unavailable: {health.get('dependencies')}")
    require(health.get('storage') == storage, f"Expected {storage} storage, got {health.get('storage')}")

    expect(client.get('/docs'), 200)
    paths = expect(client.get('/openapi.json'), 200).json()['paths']
    require('post' in paths.get('/api/videos', {}), 'OpenAPI is missing POST /api/videos')
    catalog = expect(client.get('/api/style-config'), 200).json()
    require(catalog.get('categories') and catalog.get('styles'), 'Style catalog is empty')
    preview = expect(client.get(f"/api/styles/{catalog['default_style']}/preview"), 200)
    require(preview.headers.get('content-type') == 'image/png' and preview.content.startswith(b'\x89PNG'),
            'Default style preview is missing PNG content')
    require(isinstance(expect(client.get('/api/projects'), 200).json().get('projects'), list),
            'GET /api/projects did not return a project list')

    for path in ('/api/scripts', '/api/videos'):
        expect(client.post(path, json={}), 422)
    missing_project = f'docker-smoke-missing-{uuid.uuid4().hex}'
    expect(client.get(f'/api/projects/{missing_project}/state'), 404)
    expect(client.get(f'/api/projects/{missing_project}/events'), 404)
    expect(client.get('/api/exports/' + uuid.uuid4().hex + '/file'), 404)

    project_id = f'docker-smoke-{uuid.uuid4().hex}'
    image = io.BytesIO()
    Image.new('RGB', (8, 8), 'green').save(image, format='PNG')
    data = image.getvalue()
    upload = expect(client.post('/api/images', json={
        'projectId': project_id, 'number': 1, 'kind': 'reference', 'filename': 'docker-smoke.png',
        'dataUrl': 'data:image/png;base64,' + base64.b64encode(data).decode('ascii'),
    }), 201).json()
    require(re.fullmatch(r'[a-f0-9]{32}', upload.get('id', '')), 'Upload returned an invalid image ID')
    require(upload.get('sha256') == hashlib.sha256(data).hexdigest(), 'Upload checksum differs from the PNG')
    if storage == 'postgres':
        check_project_events(client, project_id)
    return project_id


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='http://127.0.0.1:8001', help='Backend base URL')
    parser.add_argument('--storage', choices=('postgres', 'file'), default='postgres')
    args = parser.parse_args()
    token = os.getenv('AGENT_SERVICE_TOKEN', '').strip()
    headers = {'X-Service-Token': token, 'X-User-Id': 'docker-smoke'} if token else {}
    try:
        with httpx.Client(base_url=args.url, headers=headers, timeout=10, trust_env=False) as client:
            project = smoke(client, args.storage)
    except (SmokeFailure, httpx.HTTPError, ValueError, KeyError) as error:
        parser.exit(1, f'API smoke test failed: {error}\n')
    print(f'API smoke test passed ({args.storage}). Uploaded a fixture to {project}.')


if __name__ == '__main__':
    main()
