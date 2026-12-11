import base64
from hashlib import sha1

import httpx
import pytest

from backend.app.adapters.github_evidence import GitHubEvidenceClient, configured_github_files
from backend.app.domain.candidate_evidence import CandidateEvidenceError


@pytest.mark.parametrize(('variant', 'error'), [('file', None), ('symlink', 'GITHUB_FILE_UNSUPPORTED'),
    ('bad_sha', 'GITHUB_FILE_UNSUPPORTED'), ('throttled', 'GITHUB_RATE_LIMITED'), ('truncated', 'GITHUB_EVIDENCE_UNAVAILABLE')])
def test_only_exact_regular_file_is_read_from_the_pinned_tree(monkeypatch, variant, error):
    repo = 'FixtureOwner/Example'
    path = 'docs/architecture.md'
    monkeypatch.setenv('EVIDENCE_GITHUB_REPOSITORIES', repo)
    monkeypatch.setenv('EVIDENCE_GITHUB_FILES', f'{repo}:{path},{repo}:../credentials.txt,{repo}:docs/private/notes.md')
    assert configured_github_files() == {repo: [path]}
    commit, root, directory = '1' * 40, '2' * 40, '3' * 40
    content = b'# Public design\nDocumented behavior.'
    blob = sha1(f'blob {len(content)}\0'.encode() + content, usedforsecurity=False).hexdigest()
    visited = []

    def github(request):
        assert request.method == 'GET' and request.url.host == 'api.github.com'
        endpoint = request.url.path.removeprefix(f'/repos/{repo}')
        visited.append(endpoint)
        if variant == 'throttled':
            return httpx.Response(403, headers={'X-RateLimit-Remaining': '0'})
        entries = {
            '': {'full_name': repo, 'visibility': 'public', 'private': False},
            '/commits': [{'sha': commit, 'commit': {'tree': {'sha': root}}}],
            f'/git/trees/{root}': {'sha': root, 'truncated': variant == 'truncated', 'tree': [
                {'path': 'docs', 'sha': directory, 'mode': '040000', 'type': 'tree'}]},
            f'/git/trees/{directory}': {'sha': directory, 'truncated': False, 'tree': [
                {'path': 'architecture.md', 'sha': blob, 'mode': '120000' if variant == 'symlink' else '100644',
                 'type': 'blob', 'size': len(content)}]},
            f'/git/blobs/{blob}': {'sha': blob, 'size': len(content), 'encoding': 'base64',
                'content': base64.b64encode(b'x' * len(content) if variant == 'bad_sha' else content).decode()},
        }
        return httpx.Response(200, json=entries[endpoint])

    client = GitHubEvidenceClient(transport=httpx.MockTransport(github))
    with pytest.raises(CandidateEvidenceError, match='GITHUB_FILE_NOT_ALLOWED'):
        client.read_readme(repo, path='docs/other.md')
    assert not visited
    if error:
        with pytest.raises(CandidateEvidenceError, match=error):
            client.read_readme(repo, path=path)
        if variant == 'symlink':
            assert f'/git/blobs/{blob}' not in visited
    else:
        result = client.read_readme(repo, expected_commit=commit, path=path)
        assert result.body == content and result.source['path'] == path
        assert result.source['source_url'] == f'https://github.com/{repo}/blob/{commit}/{path}'
        assert visited == ['', '/commits', f'/git/trees/{root}', f'/git/trees/{directory}', f'/git/blobs/{blob}']
