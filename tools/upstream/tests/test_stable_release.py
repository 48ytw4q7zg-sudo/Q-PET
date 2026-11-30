from __future__ import annotations

import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import stable_release as stable
import attest_suite as policy
from upstream_lib import Blocked
from test_attest_suite import Fixture, ROOT, WORKFLOW


class Client(Fixture):
    def __init__(self):
        super().__init__('push')
        self.sha = self.head
        self.files[self.head].update({policy.POLICY: stable.policy_blob(), policy.ATTESTOR: stable.ATTESTOR_WORKFLOW_BLOB})
        self.proof = {'id': 101, 'run_attempt': 2, 'workflow_id': 18, 'path': policy.ATTESTOR,
                      'head_sha': self.head, 'head_branch': 'main', 'event': 'workflow_run',
                      'status': 'completed', 'conclusion': 'success',
                      'repository': {'full_name': policy.PROJECT}, 'head_repository': {'full_name': policy.PROJECT}}
        self.statuses = [{'id': 301, 'context': policy.CONTEXT, 'state': 'success',
                          'target_url': f'https://github.com/{policy.PROJECT}/actions/runs/101'}]
        self.proof_jobs = [{'id': 16, 'name': policy.PROOF_JOB, 'run_id': 101, 'run_attempt': 2,
                            'head_sha': self.proof['head_sha'], 'status': 'completed', 'conclusion': 'success',
                            'steps': [{'name': name, 'status': 'completed', 'conclusion': 'success'} for name in (
                                'Read the exact trusted main controller', policy.PROOF_STEP,
                                policy.proof_step(self.head, self.tree, 91, 1, policy.blob_sha(WORKFLOW)))]}]
        self.extra_routes.update({
            '/commits/main': lambda: {'sha': self.base},
            '/actions/workflows/suite-attest.yml': lambda: {'id': 18, 'path': policy.ATTESTOR},
            '/actions/runs/101': lambda: self.proof,
            '/actions/runs/101/attempts/2/jobs?per_page=100&page=1': lambda: {'total_count': len(self.proof_jobs), 'jobs': self.proof_jobs},
            f'/commits/{self.head}/statuses?per_page=100&page=1': lambda: self.statuses,
        })

    def get_json(self, url):
        prefix = stable.API + 'repos/' + stable.PROJECT
        assert url.startswith(prefix), url
        return self.request('GET', url[len(prefix):])


class StableReleaseTests(unittest.TestCase):
    def test_successful_candidate_ci_without_independent_proof_is_not_installation_authority(self):
        client = Client(); client.statuses.clear()
        with self.assertRaises(Blocked): stable.verified_main(client)

    def test_exact_main_accepts_only_complete_source_and_independent_attestor_proof(self):
        client = Client()
        evidence = stable.verified_main(client)
        self.assertEqual(evidence['commit'], client.sha)
        self.assertEqual(evidence['sourceTree'], client.tree)
        self.assertEqual(evidence['runId'], 91)
        self.assertEqual(evidence['runAttempt'], 1)
        self.assertEqual(evidence['attestation']['runId'], 101)
        self.assertEqual(evidence['attestation']['runAttempt'], 2)
        self.assertEqual(evidence['url'], f'https://github.com/{stable.PROJECT}/actions/runs/91')
        self.assertEqual(evidence, stable.verified_main(client, expected=evidence))
        self.assertTrue(any('attempts/2/jobs' in path for _, path in client.calls))
        self.assertTrue(all(method == 'GET' for method, _ in client.calls))

    def test_dispatch_binds_main_source_in_every_required_job(self):
        client = Client()
        client.run['event'] = 'workflow_dispatch'
        for job in client.jobs:
            job['steps'][-2]['name'] = policy.binding_step('workflow_dispatch', client.head, client.head)
        self.assertEqual(stable.verified_main(client)['commit'], client.sha)

    def test_every_main_job_requires_the_exact_successful_source_binding(self):
        for index in range(len(policy.REQUIRED_JOBS)):
            for change in ('missing', 'other-head', 'other-base', 'other-event', 'skipped', 'duplicate'):
                with self.subTest(job=index, change=change):
                    client = Client()
                    steps = client.jobs[index]['steps']
                    if change == 'missing': steps.pop(-2)
                    elif change == 'other-head': steps[-2]['name'] = policy.binding_step('push', client.head, 'b' * 40)
                    elif change == 'other-base': steps[-2]['name'] = policy.binding_step('push', 'b' * 40, client.head)
                    elif change == 'other-event': steps[-2]['name'] = policy.binding_step('workflow_dispatch', client.head, client.head)
                    elif change == 'skipped': steps[-2]['conclusion'] = 'skipped'
                    else: steps.append(copy.deepcopy(steps[-2]))
                    with self.assertRaises(Blocked): stable.verified_main(client)

    def test_new_run_or_attempt_during_source_job_collection_invalidates_old_success(self):
        for change in ('attempt', 'new-pending-run', 'new-failed-run', 'old-run-failed'):
            with self.subTest(change=change):
                client = Client()
                def drift(path):
                    if '/actions/runs/91/attempts/' not in path:
                        return
                    client.after_read = None
                    if change == 'attempt': client.run['run_attempt'] = 2
                    elif change == 'old-run-failed': client.run['conclusion'] = 'failure'
                    else:
                        newer = {**client.run, 'id': 92, 'status': 'queued' if change == 'new-pending-run' else 'completed',
                                 'conclusion': None if change == 'new-pending-run' else 'failure'}
                        client.runs.append(newer)
                        client.extra_routes['/actions/runs/92'] = lambda: newer
                client.after_read = drift
                with self.assertRaises(Blocked): stable.verified_main(client)

    def test_rejects_failed_skipped_missing_wrong_commit_jobs_and_missing_source_binding(self):
        for change in ('skipped', 'failure', 'missing', 'other_sha', 'step_skipped', 'step_missing', 'old_attempt', 'binding'):
            with self.subTest(change=change):
                client = Client()
                if change in {'skipped', 'failure'}: client.jobs[-1]['conclusion'] = change
                elif change == 'missing': client.jobs.pop()
                elif change == 'other_sha': client.jobs[-1]['head_sha'] = 'b' * 40
                elif change == 'step_skipped': client.jobs[-1]['steps'][0]['conclusion'] = 'skipped'
                elif change == 'step_missing': client.jobs[-1]['steps'].pop(0)
                elif change == 'binding': client.jobs[-1]['steps'][-2]['name'] = policy.binding_step('push', 'b' * 40, client.head)
                else: client.jobs[-1]['run_attempt'] = 2
                with self.assertRaises(Blocked): stable.verified_main(client)

    def test_rejects_fork_pr_other_workflow_or_unverified_head(self):
        for patch in ({'head_sha': 'b' * 40}, {'event': 'pull_request'}, {'head_branch': 'feature'},
                      {'workflow_id': 18}, {'path': '.github/workflows/other.yml'}, {'conclusion': 'failure'},
                      {'head_repository': {'full_name': 'other/Q-PET'}}):
            client = Client(); client.run.update(patch)
            with self.subTest(patch=patch), self.assertRaises(Blocked): stable.verified_main(client)

    def test_status_label_link_and_candidate_claim_are_not_attestation(self):
        for kind in ('pending', 'url', 'workflow', 'branch', 'event', 'fork', 'failed', 'proof-step', 'wrong-source', 'old-attempt'):
            with self.subTest(kind=kind):
                client = Client()
                if kind == 'pending': client.statuses.append({**client.statuses[0], 'id': 302, 'state': 'pending'})
                elif kind == 'url': client.statuses[0]['target_url'] = 'https://outside.invalid/actions/runs/101'
                elif kind == 'workflow': client.proof['workflow_id'] = 17
                elif kind == 'branch': client.proof['head_branch'] = 'attacker'
                elif kind == 'event': client.proof['event'] = 'pull_request'
                elif kind == 'fork': client.proof['head_repository']['full_name'] = 'other/fork'
                elif kind == 'failed': client.proof['conclusion'] = 'failure'
                elif kind == 'proof-step': client.proof_jobs[0]['steps'][-1]['conclusion'] = 'skipped'
                elif kind == 'wrong-source': client.proof_jobs[0]['steps'][-1]['name'] = policy.proof_step('e' * 40, client.tree, 91, 1, policy.blob_sha(WORKFLOW))
                else: client.proof_jobs[0]['steps'][-1]['name'] = policy.proof_step(client.head, client.tree, 91, 2, policy.blob_sha(WORKFLOW))
                with self.assertRaises(Blocked): stable.verified_main(client)

    def test_candidate_cannot_weaken_trusted_attestor_policy_or_workflow(self):
        for path in (policy.POLICY, policy.ATTESTOR):
            client = Client(); client.files[client.head][path] = 'e' * 40
            with self.subTest(path=path), self.assertRaises(Blocked): stable.verified_main(client)
        client = Client()
        client.tree_fault = lambda tree: tree.update(truncated=True)
        with self.assertRaises(Blocked): stable.verified_main(client)

    def test_newer_failed_or_pending_suite_run_overrides_an_older_green_proof(self):
        for state in ('in_progress', 'completed'):
            client = Client()
            newer = {**client.run, 'id': 92, 'status': state, 'conclusion': 'failure' if state == 'completed' else None}
            client.runs.append(newer)
            client.extra_routes['/actions/runs/92'] = lambda: newer
            with self.subTest(state=state), self.assertRaises(Blocked): stable.verified_main(client)

    def test_duplicate_or_truncated_job_and_status_evidence_fails_closed(self):
        client = Client(); client.jobs.append(copy.deepcopy(client.jobs[0]))
        with self.assertRaises(Blocked): stable.verified_main(client)
        client = Client(); client.proof_jobs.append(copy.deepcopy(client.proof_jobs[0]))
        with self.assertRaises(Blocked): stable.verified_main(client)
        client = Client()
        client.extra_routes['/actions/runs/91/attempts/1/jobs?per_page=100&page=1'] = lambda: {'total_count': 1001, 'jobs': client.jobs}
        with self.assertRaises(Blocked): stable.verified_main(client)

    def test_ordinary_suite_workflow_can_evolve_without_rotating_attestor_policy(self):
        client = Client()
        new_blob = policy.blob_sha(WORKFLOW + b'\n# More reviewed checks.\n')
        client.files[client.head][policy.WORKFLOW] = new_blob
        client.proof_jobs[0]['steps'][-1]['name'] = policy.proof_step(client.head, client.tree, 91, 1, new_blob)
        result = stable.verified_commit(client, client.head)
        self.assertEqual(result['workflowBlob'], new_blob)
        self.assertEqual(result['attestation']['policyBlob'], stable.policy_blob())

    def test_historical_official_release_is_valid_after_main_advances_but_not_diverges(self):
        client = Client(); client.base = 'e' * 40
        result = stable.verified_commit(client, client.head)
        self.assertEqual(result['commit'], client.head)
        client.ancestor_ok = False
        with self.assertRaises(Blocked): stable.verified_commit(client, client.head)

    def test_preview_binds_source_attempt_proof_attempt_and_status_identity(self):
        for changed in ('source', 'proof', 'status', 'head'):
            client = Client(); evidence = stable.verified_main(client)
            if changed == 'source': client.run['run_attempt'] = 2
            elif changed == 'proof': client.proof['run_attempt'] = 3
            elif changed == 'status': client.statuses[0]['id'] = 302
            else: client.base = 'b' * 40
            with self.subTest(changed=changed), self.assertRaises(Blocked):
                stable.verified_main(client, expected=evidence)

    def test_new_run_attempt_or_proof_status_during_collection_is_rejected(self):
        for change in ('source-attempt', 'proof-attempt', 'status', 'main'):
            client = Client()
            def drift(path):
                if '/actions/runs/101/attempts/' not in path:
                    return
                client.after_read = None
                if change == 'source-attempt': client.run['run_attempt'] = 2
                elif change == 'proof-attempt': client.proof['run_attempt'] = 3
                elif change == 'status': client.statuses[0]['id'] = 302
                else: client.base = 'e' * 40
            client.after_read = drift
            with self.subTest(change=change), self.assertRaises(Blocked): stable.verified_main(client)

    def test_pinned_attestor_workflow_matches_checked_in_reviewed_file(self):
        self.assertEqual(policy.blob_sha((ROOT / policy.ATTESTOR).read_bytes()), stable.ATTESTOR_WORKFLOW_BLOB)


if __name__ == '__main__': unittest.main()
