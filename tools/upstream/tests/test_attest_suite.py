"""Independent CI policy tests: only fixture API writes, no candidate execution."""
from __future__ import annotations

import copy
import hashlib
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import attest_suite as attest

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = (ROOT / '.github/workflows/suite.yml').read_bytes()


def digest(value):
    return hashlib.sha1(value.encode()).hexdigest()


class Fixture:
    def __init__(self, event='pull_request'):
        self.base, self.head, self.merge = (letter * 40 for letter in 'abc')
        if event != 'pull_request':
            self.head = self.base
        self.run = {'id': 91, 'run_attempt': 1, 'workflow_id': 17, 'path': attest.WORKFLOW,
                    'head_sha': self.head, 'head_branch': 'feature/update' if event == 'pull_request' else 'main',
                    'event': event, 'repository': {'full_name': attest.PROJECT},
                    'head_repository': {'full_name': attest.PROJECT}, 'status': 'completed', 'conclusion': 'success'}
        self.pr = {'number': 7, 'state': 'open', 'draft': False, 'mergeable': True, 'merge_commit_sha': self.merge,
                   'base': {'ref': 'main', 'sha': self.base, 'repo': {'full_name': attest.PROJECT}},
                   'head': {'ref': 'feature/update', 'sha': self.head, 'repo': {'full_name': attest.PROJECT}}}
        self.associated, self.runs = [self.pr], [self.run]
        self.files = {commit: {attest.WORKFLOW: attest.blob_sha(WORKFLOW)} for commit in (self.base, self.head)}
        self.tree = digest(self.head + ':')
        self.merge_tree, self.merge_parents, self.ref_merge = self.tree, [self.base, self.head], self.merge
        self.ancestor_ok = True
        self.jobs = [{'id': i + 1, 'name': name, 'run_id': 91, 'run_attempt': 1, 'head_sha': self.head,
                      'status': 'completed', 'conclusion': 'success', 'steps': [
                          {'name': step, 'status': 'completed', 'conclusion': 'success'}
                          for step in (*steps, attest.binding_step(event, self.base, self.head), attest.checkout_step(WORKFLOW))]}
                     for i, (name, steps) in enumerate(attest.REQUIRED_JOBS.items())]
        self.calls, self.writes, self.after_read, self.after_write = [], [], None, None
        self.extra_routes = {}
        self.tree_fault = None

    def git_tree(self, tree_id):
        for commit, files in self.files.items():
            dirs = {''}
            for path in files:
                parts = path.split('/')
                dirs.update('/'.join(parts[:i]) for i in range(1, len(parts)))
            for directory in dirs:
                if digest(commit + ':' + directory) != tree_id:
                    continue
                rows = {}
                prefix = directory + '/' if directory else ''
                for path, blob in files.items():
                    if not path.startswith(prefix):
                        continue
                    remaining = path[len(prefix):]
                    name = remaining.split('/')[0]
                    if '/' in remaining:
                        rows[name] = {'path': name, 'mode': '040000', 'type': 'tree', 'sha': digest(commit + ':' + prefix + name)}
                    else:
                        rows[name] = {'path': name, 'mode': '100644', 'type': 'blob', 'sha': blob}
                result = {'sha': tree_id, 'tree': list(rows.values()), 'truncated': False}
                if self.tree_fault:
                    self.tree_fault(result)
                return result
        raise AssertionError(tree_id)

    def request(self, method, path, body=None):
        self.calls.append((method, path))
        if method == 'POST':
            self.writes.append((path, copy.deepcopy(body)))
            if self.after_write:
                self.after_write(path, body)
            return {'state': body['state'], 'context': body['context']}
        if path in self.extra_routes:
            value = self.extra_routes[path]()
        elif path == '': value = {'full_name': attest.PROJECT, 'default_branch': 'main'}
        elif path == '/git/ref/heads/main': value = {'object': {'sha': self.base}}
        elif path == '/actions/workflows/suite.yml': value = {'id': 17, 'path': attest.WORKFLOW}
        elif path == '/actions/runs/91': value = self.run
        elif path.startswith('/actions/workflows/suite.yml/runs?'): value = {'workflow_runs': self.runs, 'total_count': len(self.runs)}
        elif path.startswith('/commits/') and '/pulls?' in path: value = self.associated
        elif path == '/pulls/7': value = self.pr
        elif path == '/git/ref/pull/7/merge': value = {'object': {'sha': self.ref_merge}}
        elif path == '/git/commits/' + self.merge and self.run['event'] == 'pull_request':
            value = {'sha': self.merge, 'tree': {'sha': self.merge_tree}, 'parents': [{'sha': item} for item in self.merge_parents]}
        elif path.startswith('/git/commits/'):
            commit = path.rsplit('/', 1)[1]
            value = {'sha': commit, 'tree': {'sha': digest(commit + ':')}, 'parents': []}
        elif path.startswith('/compare/'):
            before, after = path.split('/compare/')[1].split('?')[0].split('...')
            value = {'status': ('identical' if before == after else 'ahead') if self.ancestor_ok else 'diverged',
                     'base_commit': {'sha': before}, 'merge_base_commit': {'sha': before if self.ancestor_ok else 'f' * 40}}
        elif path.startswith('/git/trees/'): value = self.git_tree(path.rsplit('/', 1)[1])
        elif path == '/actions/runs/91/attempts/1/jobs?per_page=100&page=1': value = {'jobs': self.jobs, 'total_count': len(self.jobs)}
        else: raise AssertionError(path)
        result = copy.deepcopy(value)
        if self.after_read:
            self.after_read(path)
        return result


class AttestationTests(unittest.TestCase):
    def run_gate(self, fixture):
        return attest.attest(fixture, 91, 'a' * 40, WORKFLOW, 101)

    def test_empty_run_pr_array_uses_unique_current_commit_pr_and_signs_identical_trees(self):
        api = Fixture()
        result = self.run_gate(api)
        self.assertEqual(result['state'], 'success')
        self.assertEqual([(path, body['state']) for path, body in api.writes if body['context'] == attest.CONTEXT], [
            ('/statuses/' + api.head, 'pending'), ('/statuses/' + api.merge, 'pending'),
            ('/statuses/' + api.head, 'success'), ('/statuses/' + api.merge, 'success')])
        self.assertEqual({body['context'] for _, body in api.writes}, {attest.CONTEXT, attest.INTEGRATION_CONTEXT})
        self.assertTrue(all(body['target_url'].endswith('/101') for _, body in api.writes))
        self.assertFalse(any(any(term in path for term in ('artifacts', 'logs', 'cache')) for _, path in api.calls))

    def test_push_and_dispatch_main_results_emit_source_bound_stable_proof(self):
        for event in ('push', 'workflow_dispatch'):
            api = Fixture(event)
            result = self.run_gate(api)
            self.assertEqual(result, {'state': 'success', 'source_head': api.head, 'source_tree': api.tree,
                                     'source_run': 91, 'source_attempt': 1, 'workflow_blob': attest.blob_sha(WORKFLOW)})
            self.assertEqual([path for path, _ in api.writes], ['/statuses/' + api.head] * 4)
            for context in (attest.CONTEXT, attest.INTEGRATION_CONTEXT):
                self.assertEqual([body['state'] for _, body in api.writes if body['context'] == context],
                                 ['pending', 'success'])
            self.assertTrue(all(body['target_url'].endswith('/101') for _, body in api.writes))

    def test_main_integration_context_requires_complete_exact_source_evidence(self):
        for event in ('push', 'workflow_dispatch'):
            for kind in ('missing-job', 'skipped-step', 'wrong-binding', 'old-attempt', 'workflow-blob'):
                with self.subTest(event=event, kind=kind):
                    api = Fixture(event)
                    if kind == 'missing-job': api.jobs.pop()
                    elif kind == 'skipped-step': api.jobs[-1]['steps'][0]['conclusion'] = 'skipped'
                    elif kind == 'wrong-binding': api.jobs[-1]['steps'][-2]['name'] = attest.binding_step(event, api.head, 'e' * 40)
                    elif kind == 'old-attempt': api.jobs[-1]['run_attempt'] = 2
                    else: api.files[api.head][attest.WORKFLOW] = 'e' * 40
                    self.assertEqual(self.run_gate(api)['state'], 'failure')
                    for context in (attest.CONTEXT, attest.INTEGRATION_CONTEXT):
                        self.assertEqual([body['state'] for _, body in api.writes if body['context'] == context],
                                         ['pending', 'failure'])

    def test_main_rerun_and_publication_drift_revoke_both_contexts(self):
        for event in ('push', 'workflow_dispatch'):
            for status, conclusion, expected in (('queued', None, 'pending'), ('completed', 'failure', 'failure')):
                with self.subTest(event=event, status=status):
                    api = Fixture(event)
                    self.assertEqual(self.run_gate(api)['state'], 'success')
                    api.writes.clear(); api.calls.clear()
                    api.run.update(status=status, conclusion=conclusion, run_attempt=2)
                    self.assertEqual(self.run_gate(api)['state'], expected)
                    self.assertEqual({body['context'] for _, body in api.writes},
                                     {attest.CONTEXT, attest.INTEGRATION_CONTEXT})
                    self.assertTrue(all(body['state'] == expected for _, body in api.writes))
                    self.assertFalse(any('/jobs?' in path for _, path in api.calls))
            api = Fixture(event)
            def advance_attempt(_path, body):
                if body['state'] == 'success':
                    api.after_write = None
                    api.run['run_attempt'] = 2
            api.after_write = advance_attempt
            with self.assertRaises(attest.AttestationError): self.run_gate(api)
            latest = {body['context']: body['state'] for _, body in api.writes}
            self.assertEqual(latest, {attest.CONTEXT: 'pending', attest.INTEGRATION_CONTEXT: 'pending'})

    def test_rejects_fork_untrusted_event_workflow_stale_run_and_changed_controller_before_writing(self):
        for kind in ('fork', 'event', 'workflow', 'path', 'latest', 'latest-other-branch', 'controller', 'pr-fork', 'head', 'ambiguous', 'base'):
            with self.subTest(kind=kind):
                api = Fixture()
                if kind == 'fork': api.run['head_repository']['full_name'] = 'other/fork'
                elif kind == 'event': api.run['event'] = 'pull_request_target'
                elif kind == 'workflow': api.run['workflow_id'] = 18
                elif kind == 'path': api.run['path'] = '.github/workflows/untrusted.yml'
                elif kind.startswith('latest'):
                    latest = {**api.run, 'id': 92, 'head_branch': 'another' if kind.endswith('branch') else api.run['head_branch']}
                    api.runs.append(latest)
                    api.extra_routes['/actions/runs/92'] = lambda: latest
                elif kind == 'controller': api.base = 'e' * 40
                elif kind == 'pr-fork': api.pr['head']['repo']['full_name'] = 'other/fork'
                elif kind == 'head': api.pr['head']['sha'] = 'e' * 40
                elif kind == 'ambiguous': api.associated.append({**api.pr, 'number': 8})
                else: api.pr['base']['sha'] = 'e' * 40
                with self.assertRaises(attest.AttestationError): self.run_gate(api)
                self.assertFalse(api.writes)

    def test_requires_main_ancestry_exact_merge_parents_ref_and_tree(self):
        for kind in ('ancestor', 'tree', 'parents', 'merge-ref', 'mergeable'):
            with self.subTest(kind=kind):
                api = Fixture()
                if kind == 'ancestor': api.ancestor_ok = False
                elif kind == 'tree': api.merge_tree = 'e' * 40
                elif kind == 'parents': api.merge_parents.reverse()
                elif kind == 'merge-ref': api.ref_merge = 'e' * 40
                else: api.pr['mergeable'] = None
                with self.assertRaises(attest.AttestationError): self.run_gate(api)
                self.assertTrue(api.writes)
                self.assertTrue(all(body['state'] == 'pending' for _, body in api.writes))
                self.assertEqual({body['context'] for path, body in api.writes if path.endswith(api.head)},
                                 {attest.CONTEXT, attest.INTEGRATION_CONTEXT})
                if kind in ('tree', 'parents'):
                    self.assertTrue(all(path.endswith(api.head) for path, _ in api.writes),
                                    'Only a proven identical merge may have its status revoked.')

    def test_requires_all_jobs_steps_original_source_checkout_and_trusted_workflow(self):
        for kind in ('missing-job', 'skipped-job', 'failed-step', 'missing-binding', 'old-base', 'wrong-head', 'checkout-skipped', 'old-attempt', 'workflow-blob'):
            with self.subTest(kind=kind):
                api = Fixture()
                if kind == 'missing-job': api.jobs.pop()
                elif kind == 'skipped-job': api.jobs[-1]['conclusion'] = 'skipped'
                elif kind == 'failed-step': api.jobs[-1]['steps'][0]['conclusion'] = 'failure'
                elif kind == 'missing-binding': api.jobs[-1]['steps'].pop(-2)
                elif kind == 'old-base': api.jobs[-1]['steps'][-2]['name'] = attest.binding_step('pull_request', 'e' * 40, api.head)
                elif kind == 'wrong-head': api.jobs[-1]['steps'][-2]['name'] = attest.binding_step('pull_request', api.base, 'e' * 40)
                elif kind == 'checkout-skipped': api.jobs[-1]['steps'][-1]['conclusion'] = 'skipped'
                elif kind == 'old-attempt': api.jobs[-1]['run_attempt'] = 2
                else: api.files[api.head][attest.WORKFLOW] = 'e' * 40
                self.assertEqual(self.run_gate(api)['state'], 'failure')
                self.assertFalse(any(body['state'] == 'success' for _, body in api.writes))

    def test_requested_or_failed_latest_run_revokes_without_borrowing_jobs(self):
        for status, conclusion, expected in (('queued', None, 'pending'), ('in_progress', None, 'pending'), ('completed', 'failure', 'failure'), ('completed', 'cancelled', 'failure'), ('completed', 'skipped', 'failure')):
            api = Fixture(); api.run.update(status=status, conclusion=conclusion)
            self.assertEqual(self.run_gate(api)['state'], expected)
            self.assertFalse(any('/jobs?' in path for _, path in api.calls))
            self.assertTrue(all(body['state'] != 'success' for _, body in api.writes))

    def test_failed_latest_run_revokes_even_while_mergeability_is_being_recalculated(self):
        for kind in ('mergeable-unknown', 'merge-ref-mismatch'):
            api = Fixture()
            self.assertEqual(self.run_gate(api)['state'], 'success')
            api.writes.clear(); api.run['conclusion'] = 'failure'
            if kind == 'mergeable-unknown': api.pr['mergeable'] = None
            else: api.ref_merge = 'e' * 40
            self.assertEqual(self.run_gate(api)['state'], 'failure')
            last = {path: body['state'] for path, body in api.writes}
            self.assertEqual(last['/statuses/' + api.head], 'failure')
            self.assertEqual(last['/statuses/' + api.merge], 'failure')
            self.assertNotIn('/statuses/' + 'e' * 40, last)

    def test_unavailable_merge_identity_cannot_leave_previous_head_success(self):
        for status, conclusion, expected in (('queued', None, 'pending'), ('in_progress', None, 'pending'),
                                             ('completed', 'failure', 'failure')):
            for kind in ('missing-merge-sha', 'missing-both-merge-identities', 'merge-commit-unavailable',
                         'head-tree-unavailable', 'unrelated-merge'):
                with self.subTest(status=status, kind=kind):
                    api = Fixture()
                    self.assertEqual(self.run_gate(api)['state'], 'success')
                    previous = {(path, body['context']): body['state'] for path, body in api.writes}
                    api.writes.clear(); api.calls.clear()
                    api.run.update(status=status, conclusion=conclusion, run_attempt=2)
                    def unavailable():
                        raise attest.AttestationError('Fixture metadata is temporarily unavailable.')
                    if kind == 'missing-merge-sha': api.pr['merge_commit_sha'] = None
                    elif kind == 'missing-both-merge-identities':
                        api.pr['merge_commit_sha'] = None
                        api.extra_routes['/git/ref/pull/7/merge'] = unavailable
                    elif kind == 'merge-commit-unavailable':
                        api.extra_routes['/git/commits/' + api.merge] = unavailable
                    elif kind == 'head-tree-unavailable':
                        api.extra_routes['/git/commits/' + api.head] = unavailable
                    else:
                        api.pr['merge_commit_sha'] = 'e' * 40
                        api.ref_merge = 'e' * 40
                    try:
                        self.run_gate(api)
                    except attest.AttestationError:
                        pass
                    previous.update({(path, body['context']): body['state'] for path, body in api.writes})
                    for context in (attest.CONTEXT, attest.INTEGRATION_CONTEXT):
                        self.assertEqual(previous[('/statuses/' + api.head, context)], expected,
                                         'Unavailable test-merge metadata must not preserve old head authority.')
                    self.assertFalse(any(body['state'] == 'success' for _, body in api.writes))
                    self.assertFalse(any('/jobs?' in path for _, path in api.calls))
                    self.assertNotIn('/statuses/' + 'e' * 40, [path for path, _ in api.writes])

    def test_revocation_attempts_both_bound_targets_when_one_write_fails(self):
        api = Fixture()
        changed = False
        def drift(path, body):
            nonlocal changed
            if body['state'] == 'success':
                changed = True
                api.pr['head']['sha'] = 'e' * 40
            elif changed and body['state'] == 'pending' and path.endswith(api.head):
                raise attest.AttestationError('fixture revocation failure')
        api.after_write = drift
        with self.assertRaises(attest.AttestationError): self.run_gate(api)
        self.assertEqual(api.writes[-1][0], '/statuses/' + api.merge)
        self.assertEqual(api.writes[-1][1]['state'], 'pending')

    def test_drift_while_collecting_or_publishing_evidence_never_leaves_success(self):
        for kind in ('head', 'base', 'attempt', 'new-run', 'write'):
            with self.subTest(kind=kind):
                api = Fixture()
                def drift(path):
                    if '/jobs?' not in path: return
                    api.after_read = None
                    if kind == 'head': api.pr['head']['sha'] = 'e' * 40
                    elif kind == 'base': api.base = 'e' * 40
                    elif kind == 'attempt': api.run['run_attempt'] = 2
                    else:
                        newer = {**api.run, 'id': 92}
                        api.runs.append(newer)
                        api.extra_routes['/actions/runs/92'] = lambda: newer
                if kind == 'write':
                    def write_drift(_path, body):
                        if body['state'] == 'success':
                            api.after_write = None
                            api.pr['head']['sha'] = 'e' * 40
                    api.after_write = write_drift
                else: api.after_read = drift
                with self.assertRaises(attest.AttestationError): self.run_gate(api)
                self.assertEqual([body['state'] for _, body in api.writes[-2:]], ['pending', 'pending'])

    def test_trusted_workflow_requires_explicit_head_checkout_and_binding_in_every_job(self):
        attest.checkout_step(WORKFLOW)
        for value in (WORKFLOW.replace(b'github.event.pull_request.head.sha || ', b''),
                      WORKFLOW.replace(b'Bind Q-PET source', b'Unbound source', 1)):
            with self.assertRaises(attest.AttestationError): attest.checkout_step(value)

    def test_dispatch_environment_must_be_trusted_main(self):
        environment = {'GITHUB_ACTIONS': 'true', 'GITHUB_REPOSITORY': attest.PROJECT, 'GITHUB_REF': 'refs/heads/main',
                       'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_SHA': 'a' * 40,
                       'GITHUB_WORKFLOW_REF': attest.PROJECT + '/' + attest.ATTESTOR + '@refs/heads/main'}
        self.assertEqual(attest.controller_identity(environment), 'a' * 40)
        for name, value in (('GITHUB_REF', 'refs/heads/feature'), ('GITHUB_EVENT_NAME', 'pull_request'),
                            ('GITHUB_REPOSITORY', 'other/fork'), ('GITHUB_SHA', 'main'),
                            ('GITHUB_WORKFLOW_REF', attest.PROJECT + '/.github/workflows/other.yml@refs/heads/main')):
            with self.subTest(name=name), self.assertRaises(attest.AttestationError):
                attest.controller_identity({**environment, name: value})

    def test_api_cannot_write_contents_prs_refs_or_follow_candidate_urls(self):
        api = attest.StatusAPI('fixture-status-token')
        for method, path, body in (('POST', '/git/commits', {}), ('PATCH', '/git/refs/heads/main', {}),
                                   ('PATCH', '/pulls/7', {}), ('POST', '/statuses/' + 'a' * 40, {'context': 'other'}),
                                   ('GET', 'https://outside.invalid/secret', None), ('GET', '/actions/runs/91/artifacts', None),
                                   ('GET', '/actions/jobs/3/logs', None)):
            with self.subTest(method=method, path=path), self.assertRaises(attest.AttestationError):
                api.request(method, path, body)

    def test_regular_git_file_modes_and_untruncated_trees_are_required(self):
        for kind in ('tree-id', 'truncated', 'symlink'):
            api = Fixture()
            def corrupt(tree):
                if kind == 'tree-id': tree['sha'] = '0' * 40
                elif kind == 'truncated': tree['truncated'] = True
                else: tree['tree'][0]['mode'] = '120000'
            api.tree_fault = corrupt
            self.assertEqual(self.run_gate(api)['state'], 'failure')
            self.assertFalse(any(body['state'] == 'success' for _, body in api.writes))


if __name__ == '__main__': unittest.main()
