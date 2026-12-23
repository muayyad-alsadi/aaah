"""Markdown stdout callback for AI agents, tuned for minimal tokens and idempotency clarity."""

import json
import os
from pathlib import Path

from ansible import context
from ansible.plugins.callback import CallbackBase

DOCUMENTATION = '''
name: agent_md
type: stdout
short_description: Compact markdown output for AI agents
description:
  - One explicit idempotency summary line on happy runs; full per-task log on any failure, skip, warning, debug, diff, check, or verify drift.
'''

TAIL_LINES = 40    # last N lines of stderr/stdout kept per error
MAX_CHARS = 4000   # hard cap on output kept per error
LABEL_CHARS = 60   # cap on loop item labels
DIFF_LINES = 200   # cap on diff lines kept per task
HEAD_CHARS = 400   # cap on the first line of an error
MAX_TARGETS = 4    # max target paths/labels shown inline per task

KEYS = ('changed', 'ok', 'failed', 'ignored', 'skipped')
SUMMARY_KEYS = ('changed', 'ok', 'skipped', 'failed')
QUIET_ACTIONS = frozenset({
    'include_role',
    'ansible.builtin.include_role',
    'validate_argument_spec',
    'ansible.builtin.validate_argument_spec',
    'set_fact',
    'ansible.builtin.set_fact',
    'include_tasks',
    'ansible.builtin.include_tasks',
})
NOOP_WARN_ACTIONS = frozenset({'replace', 'ansible.builtin.replace'})


class CallbackModule(CallbackBase):
    CALLBACK_VERSION = 2.0
    CALLBACK_TYPE = 'stdout'
    CALLBACK_NAME = 'agent_md'

    def __init__(self):
        super().__init__()
        self._n = 0
        self._cur = None
        self._task = None
        self._targets = []
        self._errs = []
        self._tot = dict.fromkeys(KEYS, 0)
        self._verify = os.environ.get('AP_FAIL_ON_CHANGE') == '1'
        self._verbose = os.environ.get('AAAH_VERBOSE') == '1'
        self._buf = []
        self._has_detail = False
        self._first_failed_task = 0
        self._first_failed_title = ''
        self._first_failed_action = ''

    # ---------- output ----------

    def _out(self, s):
        self._buf.append(s)

    @staticmethod
    def _line(c):
        parts = [f'{k} {c[k]}' for k in KEYS if c[k]]
        return ', '.join(parts) if parts else 'ok 0'

    @staticmethod
    def _summary_line(c):
        parts = [f'{k} {c[k]}' for k in SUMMARY_KEYS]
        if c['ignored']:
            parts.append(f"ignored {c['ignored']}")
        return ', '.join(parts)

    @staticmethod
    def _short_action(task):
        action = getattr(task, 'action', '') or ''
        return action.rsplit('.', 1)[-1]

    def _task_title(self, task):
        name = (getattr(task, 'name', '') or '').strip()
        return name if name else self._short_action(task)

    def _format_targets(self):
        if not self._targets:
            return ''
        shown = self._targets[:MAX_TARGETS]
        extra = len(self._targets) - len(shown)
        tail = f', +{extra}' if extra > 0 else ''
        return f" [{', '.join(shown)}{tail}]"

    def _is_quiet(self):
        action = getattr(self._task, 'action', '') or ''
        return (
            action in QUIET_ACTIONS
            and not self._errs
            and self._cur['changed'] == 0
            and self._cur['failed'] == 0
            and self._cur['ignored'] == 0
        )

    def _flush(self):
        if self._cur is None:
            return
        for k in KEYS:
            self._tot[k] += self._cur[k]
        if self._cur['failed'] > 0 and self._first_failed_task == 0:
            self._first_failed_task = self._n
            self._first_failed_title = self._task_title(self._task)
            self._first_failed_action = self._short_action(self._task)
        if not self._is_quiet():
            action = getattr(self._task, 'action', '') or ''
            is_check = bool(context.CLIARGS.get('check'))
            noop = (
                ' (no-op)'
                if (
                    action in NOOP_WARN_ACTIONS
                    and not is_check
                    and self._cur['changed'] == 0
                    and self._cur['ok'] > 0
                    and self._cur['failed'] == 0
                )
                else ''
            )
            if noop or self._errs:
                self._has_detail = True
            title = self._task_title(self._task)
            targets = self._format_targets()
            self._out(f"t{self._n} {title}{targets}: {self._line(self._cur)}{noop}")
            for line in self._errs:
                self._out(line)
        self._cur, self._task, self._targets, self._errs = None, None, [], []

    # ---------- task boundaries ----------

    def _start(self, task):
        self._flush()
        self._n += 1
        self._task = task
        self._cur = dict.fromkeys(KEYS, 0)

    def v2_playbook_on_task_start(self, task, is_conditional):
        self._start(task)

    def v2_playbook_on_handler_task_start(self, task):
        self._start(task)

    # ---------- results ----------

    def _label(self, res):
        s = str(self._get_item_label(res))
        return s if len(s) <= LABEL_CHARS else s[:LABEL_CHARS - 3] + '...'

    def _add_target(self, val):
        if not val:
            return
        s = str(val)
        if len(s) > LABEL_CHARS:
            s = s[:LABEL_CHARS - 3] + '...'
        if s not in self._targets:
            self._targets.append(s)

    def _record_target_from_task(self, res):
        if res.get('_ansible_no_log') or res.get('censored') or getattr(self._task, 'no_log', False):
            return
        files = res.get('files')
        if isinstance(files, list) and files:
            for path in files:
                self._add_target(path)
            return
        args = getattr(self._task, 'args', None) or {}
        target = res.get('dest') or res.get('path') or args.get('dest') or args.get('path')
        if target:
            self._add_target(target)

    @staticmethod
    def _host(r):
        h = r._host.get_name()
        return '' if h in ('localhost', '127.0.0.1') else h

    @staticmethod
    def _tail(text):
        lines = str(text).rstrip().splitlines()[-TAIL_LINES:]
        return '\n'.join(lines)[-MAX_CHARS:]

    def _err(self, res, kind, host, item=None):
        self._cur[kind] += 1
        head = []
        if item is not None:
            head.append(f'[{item}]')
        if host:
            head.append(f'@{host}')
        if kind == 'ignored':
            head.append('(ignored)')
        rc = res.get('rc')
        if rc not in (None, 0):
            head.append(f'rc {rc}:')
        msg = str(res.get('msg') or '').strip()
        first, _, rest = msg.partition('\n')
        head.append(first[:HEAD_CHARS] or 'failed')
        self._errs.append('> ' + ' '.join(head))
        body = [rest] if rest else []
        err_stream = ''
        for k in ('stderr', 'module_stderr', 'exception'):
            v = str(res.get(k) or '').strip()
            if v and v != '(traceback unavailable)':
                err_stream = v
                body.append(v)
                break
        for k in ('stdout', 'module_stdout'):
            v = str(res.get(k) or '').strip()
            if v and v != err_stream and v != msg:
                body.append(v)
                break
        for chunk in body:
            for line in self._tail(chunk).splitlines():
                self._errs.append(f'> {line}')

    @staticmethod
    def _loop_items(res):
        items = res.get('results')
        if isinstance(items, list) and items and all(
                isinstance(x, dict) and ('ansible_loop_var' in x or 'item' in x) for x in items):
            return items
        return None   # e.g. dnf/apt return a non-loop 'results' list

    def _count(self, r, failed=False, ignore=False, unreachable=False,
               skipped=False):
        if self._cur is None:
            self._cur = dict.fromkeys(KEYS, 0)
        res, host = r._result, self._host(r)
        kind = 'ignored' if ignore else 'failed'

        if unreachable:
            res = dict(res, msg='unreachable: ' + str(res.get('msg') or ''))
            self._err(res, 'failed', host)
            return

        self._warn(res)
        items = self._loop_items(res)
        if items is not None:
            item_failed = False
            for x in items:
                lbl = self._label(x)
                self._warn(x, lbl)
                if x.get('failed'):
                    item_failed = True
                    self._err(x, kind, host, lbl)
                elif x.get('skipped') or 'skip_reason' in x:
                    self._cur['skipped'] += 1
                elif x.get('changed'):
                    self._cur['changed'] += 1
                    self._add_target(lbl)
                else:
                    self._cur['ok'] += 1
            if failed and not item_failed:
                self._err(res, kind, host)
            return

        if failed:
            self._err(res, kind, host)
        elif skipped or res.get('skipped'):
            self._cur['skipped'] += 1
        elif res.get('changed'):
            self._cur['changed'] += 1
            self._record_target_from_task(res)
        else:
            self._cur['ok'] += 1
            action = getattr(self._task, 'action', '') or ''
            if action in NOOP_WARN_ACTIONS:
                self._record_target_from_task(res)

    def _warn(self, res, item=None):
        # a no-op with a warning looks like success: always show it
        tag = f' [{item}]' if item is not None else ''
        msgs = [str(w) for w in res.get('warnings') or []]
        for m in msgs:
            self._errs.append(f'> warn{tag}: ' + m.strip().splitlines()[0][:200])

    def v2_on_file_diff(self, r):
        res = r._result
        items = self._loop_items(res) or [res]
        lines = []
        for x in items:
            if x.get('changed') and x.get('diff'):
                lines += self._get_diff(x['diff']).rstrip().splitlines()
        if len(lines) > DIFF_LINES:
            cut = len(lines) - DIFF_LINES
            lines = lines[:DIFF_LINES] + [f'... {cut} more diff lines']
        self._errs.extend(lines)

    @staticmethod
    def _debug_lines(text):
        lines = str(text).rstrip().splitlines()
        cut_lines = max(0, len(lines) - TAIL_LINES)
        if cut_lines:
            lines = lines[:TAIL_LINES]
        joined = '\n'.join(lines)
        cut_chars = max(0, len(joined) - MAX_CHARS)
        if cut_chars:
            joined = joined[:MAX_CHARS]
        out = joined.splitlines() if joined else []
        if cut_lines or cut_chars:
            parts = []
            if cut_lines:
                parts.append(f'{cut_lines} more lines')
            if cut_chars:
                parts.append(f'{cut_chars} more chars')
            out.append('... (' + ', '.join(parts) + ' omitted)')
        return out

    def _debug(self, r):
        # debug is how a task list reports a value: print msg or var
        if r._task.action not in ('debug', 'ansible.builtin.debug'):
            return
        for x in self._loop_items(r._result) or [r._result]:
            v = x.get('msg', {k: x[k] for k in x if not k.startswith(
                ('_ansible', 'ansible_', 'changed', 'failed', 'item'))})
            if isinstance(v, list) and all(isinstance(i, str) for i in v):
                v = '\n'.join(v)   # a list of strings: one line each
            elif not isinstance(v, str):
                v = json.dumps(v, default=str)
            self._errs.extend('> ' + ln for ln in self._debug_lines(v))

    def _record_diff_text(self, r):
        diff_text = r._result.get('diff_text')
        if isinstance(diff_text, str) and diff_text:
            self._errs.extend(diff_text.splitlines())

    def _record_edit_notes(self, r):
        # what aider_edit skipped, and what happened to it: always show it
        for x in self._loop_items(r._result) or [r._result]:
            notes = x.get('edit_notes')
            if isinstance(notes, list) and notes:
                self._has_detail = True
                self._errs.extend(f'> {line}' for line in notes)

    def v2_runner_on_ok(self, r):
        self._count(r)
        self._debug(r)
        self._record_diff_text(r)
        self._record_edit_notes(r)

    def v2_runner_on_skipped(self, r):
        # Ansible strips 'skipped' from the result before this call
        self._count(r, skipped=True)

    def v2_runner_on_failed(self, r, ignore_errors=False):
        self._count(r, failed=True, ignore=ignore_errors)

    def v2_runner_on_unreachable(self, r):
        self._count(r, unreachable=True)

    def v2_playbook_on_no_hosts_matched(self):
        self._has_detail = True
        self._out('> no hosts matched')

    # ---------- end ----------

    def _write_failure_meta(self):
        meta_path = os.environ.get('AAAH_META_FILE')
        if not meta_path or self._first_failed_task == 0:
            return
        Path(meta_path).write_text(
            json.dumps({
                'failed_task': self._first_failed_task,
                'failed_title': self._first_failed_title,
                'failed_action': self._first_failed_action,
            }),
            encoding='utf-8',
        )

    def _is_happy(self):
        return (
            not self._verbose
            and not self._has_detail
            and not context.CLIARGS.get('check')
            and not context.CLIARGS.get('diff')
            and self._tot['failed'] == 0
            and self._tot['ignored'] == 0
            and self._tot['skipped'] == 0
        )

    def v2_playbook_on_stats(self, stats):
        self._flush()
        self._write_failure_meta()
        if self._verify:
            if self._tot['changed'] == 0 and self._tot['failed'] == 0:
                if self._verbose:
                    self._display.display('verify: ok (changed 0)')
                return
            for line in self._buf:
                self._display.display(line)
            self._display.display('# summary (check mode)')
            self._display.display(self._summary_line(self._tot))
            if self._tot['changed'] > 0:
                self._display.display(
                    f"> verify failed: --check still changed {self._tot['changed']} task(s). "
                    "Make it idempotent, or set changed_when: false if read-only"
                )
                raise SystemExit(2)
            return
        if self._is_happy():
            self._display.display(self._summary_line(self._tot))
            return
        for line in self._buf:
            self._display.display(line)
        check = ' (check mode)' if context.CLIARGS.get('check') else ''
        self._display.display(f'# summary{check}')
        self._display.display(self._summary_line(self._tot))
