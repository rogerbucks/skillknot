#!/usr/bin/env python3
"""Deterministic renderer for roadmap-v1 GitHub issues.

Extracts a fenced `roadmap-v1` JSON payload from a GitHub issue (or local file),
optionally resolves live open/closed/merged status for linked issues and PRs via
`gh`, auto-marks items `done` when all linked refs are closed/merged, writes a
standalone responsive HTML viewer, and optionally prints the first outstanding
stage (`--next`).
"""

from __future__ import annotations

import argparse
import base64
import copy
import html
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ISSUE_SPEC_RE = re.compile(r"^([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)#(\d+)$")
FENCE_RE = re.compile(
    r"(?ms)^[ \t]{0,3}(`{3,}|~{3,})[ \t]*json[ \t]*\r?\n(.*?)\r?\n[ \t]{0,3}\1[ \t]*$"
)
REPO_TOKEN_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
GRAPHQL_CHUNK_SIZE = 25

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>__PAGE_TITLE__</title>
  <script src="https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js"></script>
  <style>
__FONT_CSS__
    * { box-sizing: border-box; }
    body {
      background: var(--background);
      color: var(--foreground);
      font-size: 14px;
      line-height: 1.45;
    }
    .no-scrollbar::-webkit-scrollbar { height: 6px; width: 6px; }
    .no-scrollbar::-webkit-scrollbar-thumb {
      background: var(--border);
      border-radius: 9999px;
    }
    .card-hover {
      transition: transform 120ms ease, border-color 120ms ease;
    }
    .card-hover:hover {
      border-color: var(--primary);
      transform: translateY(-1px);
    }
    .badge-dot {
      width: 7px;
      height: 7px;
      border-radius: 9999px;
      display: inline-block;
      flex-shrink: 0;
    }
    .modal-backdrop {
      background: color-mix(in srgb, var(--background) 65%, transparent);
      backdrop-filter: blur(4px);
    }
    .chip-active {
      background: var(--primary);
      color: var(--primary-foreground);
      border-color: var(--primary);
    }
    .view-btn-active {
      background: var(--card);
      color: var(--foreground);
      border-color: var(--border);
      box-shadow: 0 1px 2px color-mix(in srgb, var(--foreground) 10%, transparent);
    }
  </style>
</head>
<body class="bg-[var(--background)] text-[var(--foreground)] antialiased p-4 sm:p-6 m-0">
  <div class="max-w-[1440px] mx-auto space-y-5 min-w-0">

    <!-- Header -->
    <header class="bg-[var(--card)] border border-[var(--border)] rounded-2xl p-4 sm:p-5 space-y-4">
      <div class="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-3">
        <div class="space-y-1 min-w-0">
          <div id="header-badges" class="flex flex-wrap items-center gap-2"></div>
          <h1 id="header-title" class="text-xl sm:text-2xl font-semibold tracking-tight text-[var(--foreground)]"></h1>
          <p id="header-subtitle" class="text-xs sm:text-sm text-[var(--muted-foreground)]"></p>
        </div>

        <div class="flex flex-wrap gap-2 shrink-0">
          <div class="px-3 py-2 rounded-xl bg-[var(--content)] border border-[var(--card-border)] text-center min-w-[78px]">
            <div id="stat-stages" class="text-lg font-semibold tabular-nums text-[var(--foreground)]">0</div>
            <div class="text-xs text-[var(--muted-foreground)]">Stages left</div>
          </div>
          <div class="px-3 py-2 rounded-xl bg-[var(--content)] border border-[var(--card-border)] text-center min-w-[78px]">
            <div id="stat-items" class="text-lg font-semibold tabular-nums text-[var(--foreground)]">0</div>
            <div class="text-xs text-[var(--muted-foreground)]">Workstreams</div>
          </div>
          <div class="px-3 py-2 rounded-xl bg-[var(--content)] border border-[var(--card-border)] text-center min-w-[78px]">
            <div id="stat-gates" class="text-lg font-semibold tabular-nums text-[var(--warning)]">0</div>
            <div class="text-xs text-[var(--muted-foreground)]">Gates</div>
          </div>
        </div>
      </div>

      <!-- Progress Rail -->
      <div class="overflow-x-auto no-scrollbar pb-1">
        <div id="milestone-rail" class="flex items-center gap-2 min-w-max"></div>
      </div>
    </header>

    <!-- Controls Bar -->
    <section class="bg-[var(--card)] border border-[var(--border)] rounded-2xl p-3 sm:p-4 space-y-3">
      <div class="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
        <!-- View Switcher + Expand/Collapse -->
        <div class="flex flex-wrap items-center gap-2">
          <div class="inline-flex items-center p-1 rounded-xl bg-[var(--content)] border border-[var(--card-border)]" role="tablist" aria-label="Roadmap view mode">
            <button type="button" data-view="train" class="view-btn px-3 py-1.5 rounded-lg text-xs font-medium border border-transparent text-[var(--muted-foreground)] hover:text-[var(--foreground)] cursor-pointer">
              Vertical Roadmap
            </button>
            <button type="button" data-view="board" class="view-btn px-3 py-1.5 rounded-lg text-xs font-medium border border-transparent text-[var(--muted-foreground)] hover:text-[var(--foreground)] cursor-pointer">
              Roadmap Board
            </button>
            <button type="button" data-view="table" class="view-btn px-3 py-1.5 rounded-lg text-xs font-medium border border-transparent text-[var(--muted-foreground)] hover:text-[var(--foreground)] cursor-pointer">
              All Items Table
            </button>
          </div>

          <div id="expand-controls" class="inline-flex items-center gap-1.5">
            <button id="btn-expand-all" type="button" class="px-2.5 py-1.5 rounded-lg text-xs font-medium border border-[var(--border)] bg-[var(--content)] text-[var(--foreground)] hover:border-[var(--primary)] cursor-pointer">
              Expand all
            </button>
            <button id="btn-collapse-all" type="button" class="px-2.5 py-1.5 rounded-lg text-xs font-medium border border-[var(--border)] bg-[var(--content)] text-[var(--muted-foreground)] hover:text-[var(--foreground)] cursor-pointer">
              Collapse all
            </button>
          </div>

          <button id="toggle-merged" type="button" class="px-2.5 py-1.5 rounded-lg text-xs font-medium border border-[var(--border)] bg-[var(--content)] text-[var(--muted-foreground)] hover:text-[var(--foreground)] cursor-pointer">
            Hide done
          </button>
        </div>

        <!-- Search -->
        <div class="relative min-w-0 sm:w-64">
          <input
            id="search-input"
            type="search"
            placeholder="Search #issue, repo, or topic..."
            aria-label="Search roadmap items"
            class="w-full px-3 py-1.5 rounded-lg text-xs bg-[var(--content)] border border-[var(--border)] text-[var(--foreground)] placeholder:text-[var(--placeholder)] focus:outline-none focus:border-[var(--primary)]"
          />
        </div>
      </div>

      <!-- Repo + Owner Filter Row -->
      <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pt-2 border-t border-[var(--card-border)]">
        <div id="repo-filters" class="flex items-center gap-1.5 overflow-x-auto no-scrollbar" role="group" aria-label="Filter by repository"></div>
        <div id="owner-filters" class="flex items-center gap-1.5 overflow-x-auto no-scrollbar" role="group" aria-label="Filter by owner"></div>
      </div>
    </section>

    <!-- Main Dynamic Container -->
    <main id="roadmap-root" class="min-w-0"></main>

    <!-- Collapsible Parked / Can Wait Drawer -->
    <section id="parked-section" class="bg-[var(--card)] border border-[var(--border)] rounded-2xl overflow-hidden">
      <button id="parked-toggle" type="button" class="w-full px-4 sm:px-5 py-3.5 flex items-center justify-between gap-3 text-left hover:bg-[var(--content)] cursor-pointer" aria-expanded="false" aria-controls="parked-panel">
        <div class="flex flex-wrap items-center gap-2">
          <span class="badge-dot" style="background: var(--muted-foreground)"></span>
          <span class="text-sm font-semibold text-[var(--foreground)]">Parked / Can Wait Backlog</span>
          <span id="parked-count" class="text-xs px-2 py-0.5 rounded-full bg-[var(--content)] border border-[var(--card-border)] text-[var(--muted-foreground)]"></span>
        </div>
        <span id="parked-chevron" class="text-xs font-medium text-[var(--muted-foreground)]">Show ▼</span>
      </button>
      <div id="parked-panel" class="hidden border-t border-[var(--border)] p-4 sm:p-5 space-y-4">
        <div id="parked-grid" class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5"></div>
        <div id="not-agreed-list" class="space-y-2"></div>
      </div>
    </section>

    <!-- Footer Legend -->
    <footer class="flex flex-wrap items-center justify-between gap-2 px-1 text-xs text-[var(--muted-foreground)]">
      <div class="flex flex-wrap items-center gap-x-4 gap-y-1">
        <span class="inline-flex items-center gap-1.5"><span class="badge-dot" style="background: var(--success)"></span> Done / Merged</span>
        <span class="inline-flex items-center gap-1.5"><span class="badge-dot" style="background: var(--primary)"></span> Planned / Active</span>
        <span class="inline-flex items-center gap-1.5"><span class="badge-dot" style="background: var(--warning)"></span> Review / Decision Gate</span>
        <span class="inline-flex items-center gap-1.5"><span class="badge-dot" style="background: var(--muted-foreground)"></span> Optional / Later</span>
      </div>
      <span>Every #issue link opens directly on GitHub · Click any card for prerequisites & acceptance criteria</span>
    </footer>
  </div>

  <!-- Detail Modal -->
  <div id="detail-modal" class="hidden fixed inset-0 z-50 modal-backdrop flex items-end sm:items-center justify-center p-0 sm:p-4" role="dialog" aria-modal="true" aria-labelledby="modal-title">
    <div class="bg-[var(--card)] border border-[var(--border)] rounded-t-2xl sm:rounded-2xl w-full sm:max-w-lg max-h-[88vh] overflow-y-auto shadow-2xl">
      <div class="sticky top-0 bg-[var(--card)] border-b border-[var(--border)] px-5 py-4 flex items-start justify-between gap-3">
        <div class="space-y-1 min-w-0">
          <div id="modal-stage" class="text-xs font-medium text-[var(--muted-foreground)]"></div>
          <h2 id="modal-title" class="text-base sm:text-lg font-semibold text-[var(--foreground)]"></h2>
        </div>
        <button id="modal-close" type="button" class="px-2.5 py-1 rounded-lg text-xs font-medium border border-[var(--border)] bg-[var(--content)] text-[var(--muted-foreground)] hover:text-[var(--foreground)] cursor-pointer shrink-0">
          Close
        </button>
      </div>
      <div id="modal-body" class="p-5 space-y-4"></div>
    </div>
  </div>

  <script id="roadmap-data" type="application/json">__ROADMAP_JSON__</script>
  <script>
    const ROADMAP = JSON.parse(document.getElementById('roadmap-data').textContent);
    const OWNER_REPO = ROADMAP.owner_repo || '';
    const DEFAULT_OWNER = OWNER_REPO.includes('/') ? OWNER_REPO.split('/')[0] : '';
    const MILESTONES = ROADMAP.milestones || [];
    const STAGES = ROADMAP.stages || [];
    const PARKED = ROADMAP.parked || [];
    const NOT_AGREED = ROADMAP.not_agreed || [];
    const REPOS = ROADMAP.repos || [...new Set(STAGES.flatMap(s => (s.items || []).map(i => i.repo)).filter(Boolean))];
    const CHART_VARS = ['var(--chart-1)', 'var(--chart-3)', 'var(--chart-4)', 'var(--chart-5)', 'var(--chart-6)', 'var(--chart-2)'];

    function fullRepo(repo) {
      if (!repo) return OWNER_REPO;
      if (repo.includes('/')) return repo;
      return DEFAULT_OWNER ? `${DEFAULT_OWNER}/${repo}` : repo;
    }

    function issueUrl(repo, num, isPr = false) {
      const target = fullRepo(repo);
      return `https://github.com/${target}/${isPr ? 'pull' : 'issues'}/${num}`;
    }

    function repoColor(repo) {
      const idx = REPOS.indexOf(repo);
      return CHART_VARS[(idx >= 0 ? idx : 0) % CHART_VARS.length];
    }

    // Start on Vertical Roadmap with ALL shipping points collapsed by default
    const state = {
      view: 'train',
      repo: 'All',
      owner: 'All',
      search: '',
      hideMerged: false,
      expanded: {}
    };

    function statusMeta(status) {
      if (status === 'done') return { label: 'Done', color: 'var(--success)' };
      if (status === 'active') return { label: 'Now', color: 'var(--primary)' };
      if (status === 'gate') return { label: 'Gate', color: 'var(--warning)' };
      if (status === 'optional') return { label: 'Optional', color: 'var(--muted-foreground)' };
      return { label: 'Planned', color: 'var(--primary)' };
    }

    function toneColor(tone) {
      if (tone === 'success') return 'var(--success)';
      if (tone === 'warning') return 'var(--warning)';
      if (tone === 'error') return 'var(--error)';
      if (tone === 'primary') return 'var(--primary)';
      return 'var(--muted-foreground)';
    }

    function escapeHtml(str) {
      return String(str == null ? '' : str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
    }

    function renderHeader() {
      const header = ROADMAP.header || {};
      document.getElementById('header-title').textContent = header.title || 'Completion Roadmap';
      document.getElementById('header-subtitle').textContent = header.subtitle || '';
      const badges = [...(header.badges || [])];
      if (ROADMAP.updated_label) {
        badges.push({ label: ROADMAP.updated_label, tone: 'muted' });
      }
      document.getElementById('header-badges').innerHTML = badges.map(b => {
        const color = toneColor(b.tone);
        const dot = b.dot ? `<span class="badge-dot" style="background: ${color}"></span>` : '';
        const textStyle = b.dot ? 'color: var(--muted-foreground);' : `color: ${color};`;
        return `<span class="inline-flex items-center gap-1.5 text-xs font-medium px-2.5 py-0.5 rounded-full border border-[var(--border)] bg-[var(--content)]" style="${textStyle}">${dot}${escapeHtml(b.label)}</span>`;
      }).join('');
    }

    function renderFilterChips() {
      const repoHtml = [
        `<span class="text-xs font-medium text-[var(--muted-foreground)] mr-1 shrink-0">Repo:</span>`,
        `<button type="button" data-repo="All" class="repo-chip px-2.5 py-1 rounded-full text-xs font-medium border border-[var(--border)] bg-[var(--content)] text-[var(--muted-foreground)] hover:text-[var(--foreground)] whitespace-nowrap cursor-pointer">All repos</button>`,
        ...REPOS.map(r =>
          `<button type="button" data-repo="${escapeHtml(r)}" class="repo-chip px-2.5 py-1 rounded-full text-xs font-medium border border-[var(--border)] bg-[var(--content)] text-[var(--muted-foreground)] hover:text-[var(--foreground)] whitespace-nowrap cursor-pointer">${escapeHtml(r)}</button>`
        )
      ].join('');
      document.getElementById('repo-filters').innerHTML = repoHtml;

      const owners = [];
      STAGES.forEach(s => (s.items || []).forEach(i => (i.owners || []).forEach(o => {
        if (!owners.includes(o)) owners.push(o);
      })));
      const ownerHtml = [
        `<span class="text-xs font-medium text-[var(--muted-foreground)] mr-1 shrink-0">Owner:</span>`,
        `<button type="button" data-owner="All" class="owner-chip px-2.5 py-1 rounded-full text-xs font-medium border border-[var(--border)] bg-[var(--content)] text-[var(--muted-foreground)] hover:text-[var(--foreground)] whitespace-nowrap cursor-pointer">All</button>`,
        ...owners.map(o =>
          `<button type="button" data-owner="${escapeHtml(o)}" class="owner-chip px-2.5 py-1 rounded-full text-xs font-medium border border-[var(--border)] bg-[var(--content)] text-[var(--muted-foreground)] hover:text-[var(--foreground)] whitespace-nowrap cursor-pointer">${escapeHtml(o)}</button>`
        )
      ].join('');
      document.getElementById('owner-filters').innerHTML = ownerHtml;

      document.querySelectorAll('.repo-chip').forEach(btn => {
        btn.addEventListener('click', () => { state.repo = btn.dataset.repo; render(); });
      });
      document.querySelectorAll('.owner-chip').forEach(btn => {
        btn.addEventListener('click', () => { state.owner = btn.dataset.owner; render(); });
      });
    }

    function itemMatches(item, stage) {
      if (state.hideMerged && item.status === 'done') return false;
      if (state.repo !== 'All' && item.repo !== state.repo) return false;
      if (state.owner !== 'All' && !(item.owners || []).includes(state.owner)) return false;
      if (state.search.trim()) {
        const q = state.search.trim().toLowerCase();
        const refStr = (item.refs || []).map(r => `#${r.n} ${r.n}`).join(' ');
        const hay = `${stage.code} ${stage.title} ${item.repo} ${item.title} ${item.summary} ${(item.owners || []).join(' ')} ${refStr}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    }

    function isStageExpanded(stageId) {
      if (state.search.trim() || state.repo !== 'All' || state.owner !== 'All') return true;
      return Boolean(state.expanded[stageId]);
    }

    function renderRefLinks(repo, refs) {
      if (!refs || !refs.length) return '';
      return refs.map(r => {
        const url = issueUrl(repo, r.n, r.pr);
        const prefix = r.pr ? 'PR #' : '#';
        const stateTitle = r.closed ? ' title="Closed / Merged on GitHub"' : '';
        const closedDot = r.closed ? `<span class="badge-dot" style="background: var(--success)"></span>` : '';
        return `<a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer" onclick="event.stopPropagation()"${stateTitle} class="inline-flex items-center gap-1 font-mono text-xs px-1.5 py-0.5 rounded bg-[var(--content)] border border-[var(--card-border)] text-[var(--link)] hover:border-[var(--primary)] hover:underline whitespace-nowrap">${closedDot}${prefix}${r.n} ↗</a>`;
      }).join('');
    }

    function renderRail() {
      const rail = document.getElementById('milestone-rail');
      rail.innerHTML = MILESTONES.map((m, idx) => {
        const isDone = m.state === 'done';
        const isActive = m.state === 'active';
        const isMilestone = m.state === 'milestone';
        const isOpt = m.state === 'optional';
        const dotBg = isDone ? 'var(--success)'
          : isActive ? 'var(--chart-1)'
          : isMilestone ? 'var(--chart-5)'
          : isOpt ? 'var(--muted-foreground)'
          : 'var(--primary)';
        const borderStyle = isActive || isMilestone ? `border-color: ${dotBg};` : '';
        const arrow = idx < MILESTONES.length - 1
          ? `<span class="text-xs text-[var(--muted-foreground)] select-none">→</span>`
          : '';
        const clickable = STAGES.some(s => s.id === m.id);
        return `
          <button
            type="button"
            ${clickable ? `data-jump="${escapeHtml(m.id)}"` : 'disabled'}
            class="flex items-center gap-2 px-3 py-1.5 rounded-xl border border-[var(--border)] bg-[var(--content)] text-left ${clickable ? 'hover:border-[var(--primary)] cursor-pointer' : 'opacity-85 cursor-default'} shrink-0"
            style="${borderStyle}"
          >
            <span class="badge-dot" style="background:${dotBg}"></span>
            <span class="leading-tight">
              <span class="block text-xs font-semibold text-[var(--foreground)] whitespace-nowrap">${escapeHtml(m.label)}</span>
              <span class="block text-xs text-[var(--muted-foreground)] whitespace-nowrap">${escapeHtml(m.sub)}</span>
            </span>
          </button>
          ${arrow}
        `;
      }).join('');

      rail.querySelectorAll('[data-jump]').forEach(btn => {
        btn.addEventListener('click', () => {
          const id = btn.dataset.jump;
          if (state.view === 'train') {
            state.expanded[id] = true;
            render();
          }
          const el = document.getElementById(`stage-${id}`);
          if (el) el.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'center' });
        });
      });
    }

    function renderStats() {
      let totalItems = 0;
      let totalGates = 0;
      let stagesLeft = 0;
      STAGES.forEach(s => {
        const items = s.items || [];
        if (items.some(i => i.status !== 'done')) stagesLeft++;
        items.forEach(i => {
          if (itemMatches(i, s)) {
            totalItems++;
            if (i.kind === 'gate') totalGates++;
          }
        });
      });
      document.getElementById('stat-stages').textContent = stagesLeft;
      document.getElementById('stat-items').textContent = totalItems;
      document.getElementById('stat-gates').textContent = totalGates;
    }

    function renderCard(item, stage) {
      const meta = statusMeta(item.status);
      const ownersHtml = (item.owners || []).map(o =>
        `<span class="text-xs font-medium px-2 py-0.5 rounded-full border border-[var(--card-border)] bg-[var(--content)] text-[var(--foreground)]">${escapeHtml(o)}</span>`
      ).join('');
      const rColor = repoColor(item.repo);

      return `
        <div
          role="button"
          tabindex="0"
          data-stage="${escapeHtml(stage.id)}"
          data-item="${escapeHtml(item.id)}"
          class="card-hover w-full text-left p-3 rounded-xl bg-[var(--background)] border border-[var(--border)] space-y-2.5 cursor-pointer"
          style="${item.kind === 'gate' ? 'border-left: 3px solid var(--warning);' : item.status === 'done' ? 'border-left: 3px solid var(--success);' : ''}"
        >
          <div class="flex items-start justify-between gap-2">
            <div class="space-y-1 min-w-0">
              <span class="inline-flex items-center gap-1 text-xs font-mono font-medium px-2 py-0.5 rounded border border-[var(--card-border)] bg-[var(--content)]" style="color:${rColor}">
                ${escapeHtml(item.repo)}
              </span>
              <div class="text-sm font-semibold text-[var(--foreground)] leading-snug">${escapeHtml(item.title)}</div>
            </div>
            <span class="inline-flex items-center gap-1 text-xs font-medium whitespace-nowrap shrink-0 text-[var(--muted-foreground)]">
              <span class="badge-dot" style="background:${meta.color}"></span>
              ${escapeHtml(meta.label)}
            </span>
          </div>
          <p class="text-xs text-[var(--muted-foreground)] leading-relaxed">${escapeHtml(item.summary)}</p>
          <div class="space-y-1.5 pt-1">
            <div class="flex flex-wrap items-center gap-1">${ownersHtml}</div>
            <div class="flex flex-wrap items-center gap-1">${renderRefLinks(item.repo, item.refs)}</div>
          </div>
        </div>
      `;
    }

    function renderTrain() {
      const rows = STAGES.map((stage, idx) => {
        const filtered = (stage.items || []).filter(i => itemMatches(i, stage));
        if (!filtered.length && (state.repo !== 'All' || state.owner !== 'All' || state.search.trim())) return '';

        const expanded = isStageExpanded(stage.id);
        const repoBadges = [...new Set(filtered.map(i => i.repo))].map(r =>
          `<span class="font-mono text-xs px-2 py-0.5 rounded border border-[var(--card-border)] bg-[var(--content)]" style="color:${repoColor(r)}">${escapeHtml(r)}</span>`
        ).join('');

        const coversHtml = (stage.covers || []).length
          ? `
            <div class="flex flex-wrap items-center gap-1.5 pt-1">
              <span class="text-xs font-semibold text-[var(--muted-foreground)] mr-0.5">Covers:</span>
              ${stage.covers.map(label =>
                `<span class="text-xs font-medium px-2.5 py-0.5 rounded-full bg-[var(--content)] border border-[var(--border)] text-[var(--foreground)]">${escapeHtml(label)}</span>`
              ).join('')}
            </div>
          `
          : '';

        const detailsHtml = !expanded
          ? ''
          : filtered.length
            ? `<div class="grid grid-cols-1 md:grid-cols-2 gap-2.5 pt-3 mt-2 border-t border-[var(--card-border)]">${filtered.map(i => renderCard(i, stage)).join('')}</div>`
            : `<div class="p-3 mt-2 rounded-xl border border-dashed border-[var(--border)] text-xs text-[var(--muted-foreground)]">No items match filters</div>`;

        return `
          <div id="stage-${escapeHtml(stage.id)}" class="relative flex gap-3 sm:gap-4">
            <div class="flex flex-col items-center shrink-0 pt-2">
              <div class="w-4 h-4 rounded-full border-2 border-[var(--card)]" style="background:${stage.accent}; box-shadow: 0 0 0 2px ${stage.accent};"></div>
              ${idx < STAGES.length - 1 ? `<div class="w-0.5 flex-1 bg-[var(--border)] my-1.5 min-h-[20px]"></div>` : ''}
            </div>
            <div class="flex-1 min-w-0 pb-4">
              <div class="bg-[var(--card)] border border-[var(--border)] rounded-2xl p-4 space-y-2" style="${stage.isMilestone ? `border-color:${stage.accent};` : ''}">
                <button
                  type="button"
                  data-toggle-stage="${escapeHtml(stage.id)}"
                  aria-expanded="${expanded}"
                  class="w-full text-left flex flex-col sm:flex-row sm:items-start justify-between gap-2 cursor-pointer"
                >
                  <div class="min-w-0 space-y-1 flex-1">
                    <div class="flex flex-wrap items-center gap-2">
                      <span class="text-xs font-semibold px-2.5 py-0.5 rounded-full border" style="color:${stage.accent}; border-color:${stage.accent}; background: color-mix(in srgb, ${stage.accent} 10%, transparent);">${escapeHtml(stage.code)}</span>
                      <span class="text-xs px-2 py-0.5 rounded-full bg-[var(--content)] border border-[var(--card-border)] text-[var(--muted-foreground)]">${escapeHtml(stage.tag)}</span>
                      ${repoBadges}
                    </div>
                    <h2 class="text-base font-semibold text-[var(--foreground)]">${escapeHtml(stage.title)}</h2>
                    <p class="text-xs text-[var(--muted-foreground)]">${escapeHtml(stage.subtitle)}</p>
                  </div>
                  <div class="flex items-center gap-2 shrink-0 sm:pt-0.5">
                    <span class="text-xs font-medium text-[var(--muted-foreground)]">${filtered.length} items</span>
                    <span class="text-xs font-medium px-2.5 py-1 rounded-lg border border-[var(--border)] bg-[var(--content)] text-[var(--foreground)]">
                      ${expanded ? 'Hide details ▲' : 'Show details ▼'}
                    </span>
                  </div>
                </button>
                ${coversHtml}
                ${detailsHtml}
              </div>
            </div>
          </div>
        `;
      }).join('');

      return rows || `<div class="bg-[var(--card)] border border-[var(--border)] rounded-2xl p-8 text-center text-sm text-[var(--muted-foreground)]">No roadmap items match your current filters.</div>`;
    }

    function renderBoard() {
      const cols = STAGES.map(stage => {
        const filtered = (stage.items || []).filter(i => itemMatches(i, stage));
        const body = filtered.length
          ? filtered.map(i => renderCard(i, stage)).join('')
          : `<div class="p-4 rounded-xl border border-dashed border-[var(--border)] text-center text-xs text-[var(--muted-foreground)]">No items match filters</div>`;
        return `
          <section
            id="stage-${escapeHtml(stage.id)}"
            class="w-[310px] sm:w-[340px] shrink-0 flex flex-col bg-[var(--card)] border border-[var(--border)] rounded-2xl overflow-hidden"
            style="border-top: 3px solid ${stage.accent};"
          >
            <div class="p-4 border-b border-[var(--border)] space-y-1.5">
              <div class="flex items-center justify-between gap-2">
                <span class="text-xs font-semibold uppercase tracking-wider" style="color:${stage.accent}">${escapeHtml(stage.code)}</span>
                <span class="text-xs font-medium px-2 py-0.5 rounded-full border border-[var(--card-border)] bg-[var(--content)] text-[var(--muted-foreground)]">${escapeHtml(stage.tag)}</span>
              </div>
              <h2 class="text-base font-semibold text-[var(--foreground)] leading-snug">${escapeHtml(stage.title)}</h2>
              <p class="text-xs text-[var(--muted-foreground)]">${escapeHtml(stage.subtitle)}</p>
            </div>
            <div class="p-3 space-y-2.5 flex-1">
              ${body}
            </div>
          </section>
        `;
      }).join('');

      return `<div class="flex gap-4 overflow-x-auto no-scrollbar pb-2 items-stretch">${cols}</div>`;
    }

    function renderTable() {
      const flat = [];
      STAGES.forEach(s => (s.items || []).forEach(i => { if (itemMatches(i, s)) flat.push({ stage: s, item: i }); }));
      if (!flat.length) {
        return `<div class="bg-[var(--card)] border border-[var(--border)] rounded-2xl p-8 text-center text-sm text-[var(--muted-foreground)]">No roadmap items match your current filters.</div>`;
      }
      const rows = flat.map(({ stage, item }) => {
        const meta = statusMeta(item.status);
        return `
          <tr data-stage="${escapeHtml(stage.id)}" data-item="${escapeHtml(item.id)}" class="border-t border-[var(--border)] hover:bg-[var(--content)] cursor-pointer">
            <td class="px-4 py-3 whitespace-nowrap">
              <span class="text-xs font-semibold" style="color:${stage.accent}">${escapeHtml(stage.code)}</span>
            </td>
            <td class="px-4 py-3 whitespace-nowrap">
              <span class="font-mono text-xs font-medium" style="color:${repoColor(item.repo)}">${escapeHtml(item.repo)}</span>
            </td>
            <td class="px-4 py-3 min-w-[220px]">
              <div class="text-sm font-medium text-[var(--foreground)]">${escapeHtml(item.title)}</div>
              <div class="text-xs text-[var(--muted-foreground)] line-clamp-2 mt-0.5">${escapeHtml(item.summary)}</div>
            </td>
            <td class="px-4 py-3 whitespace-nowrap">
              <span class="inline-flex items-center gap-1.5 text-xs text-[var(--foreground)]">
                <span class="badge-dot" style="background:${meta.color}"></span>
                ${escapeHtml(meta.label)}
              </span>
            </td>
            <td class="px-4 py-3 whitespace-nowrap text-xs text-[var(--muted-foreground)]">${escapeHtml((item.owners || []).join(', '))}</td>
            <td class="px-4 py-3 min-w-[180px]">
              <div class="flex flex-wrap gap-1">${renderRefLinks(item.repo, item.refs)}</div>
            </td>
          </tr>
        `;
      }).join('');

      return `
        <div class="bg-[var(--card)] border border-[var(--border)] rounded-2xl overflow-hidden">
          <div class="overflow-x-auto no-scrollbar">
            <table class="w-full text-left border-collapse">
              <thead>
                <tr class="bg-[var(--content)] text-xs font-semibold text-[var(--muted-foreground)] uppercase tracking-wider">
                  <th class="px-4 py-3">Stage</th>
                  <th class="px-4 py-3">Repo</th>
                  <th class="px-4 py-3">Workstream</th>
                  <th class="px-4 py-3">Status</th>
                  <th class="px-4 py-3">Owner</th>
                  <th class="px-4 py-3">GitHub Links</th>
                </tr>
              </thead>
              <tbody>${rows}</tbody>
            </table>
          </div>
        </div>
      `;
    }

    function openDetail(stageId, itemId) {
      const stage = STAGES.find(s => s.id === stageId);
      if (!stage) return;
      const item = (stage.items || []).find(i => i.id === itemId);
      if (!item) return;
      const meta = statusMeta(item.status);

      document.getElementById('modal-stage').innerHTML =
        `<span style="color:${stage.accent}" class="font-semibold">${escapeHtml(stage.code)}</span> · <span class="font-mono" style="color:${repoColor(item.repo)}">${escapeHtml(item.repo)}</span>`;
      document.getElementById('modal-title').textContent = item.title;

      const refsHtml = renderRefLinks(item.repo, item.refs)
        || `<span class="text-xs text-[var(--muted-foreground)]">Release gate — applies to all merged items in ${escapeHtml(stage.code)}.</span>`;

      document.getElementById('modal-body').innerHTML = `
        <div class="flex flex-wrap items-center gap-2">
          <span class="inline-flex items-center gap-1.5 text-xs font-medium px-2.5 py-1 rounded-full bg-[var(--content)] border border-[var(--card-border)]">
            <span class="badge-dot" style="background:${meta.color}"></span>
            ${escapeHtml(meta.label)}
          </span>
          ${(item.owners || []).map(o => `<span class="text-xs font-medium px-2.5 py-1 rounded-full bg-[var(--content)] border border-[var(--card-border)] text-[var(--foreground)]">Owner: ${escapeHtml(o)}</span>`).join('')}
        </div>

        <p class="text-sm text-[var(--foreground)] leading-relaxed">${escapeHtml(item.summary)}</p>

        <div class="space-y-1.5">
          <h3 class="text-xs font-semibold uppercase tracking-wider text-[var(--muted-foreground)]">Linked GitHub Issues / PRs</h3>
          <div class="flex flex-wrap gap-1.5">${refsHtml}</div>
        </div>

        <div class="space-y-1.5">
          <h3 class="text-xs font-semibold uppercase tracking-wider text-[var(--muted-foreground)]">Prerequisites</h3>
          <ul class="space-y-1 text-xs text-[var(--foreground)] list-disc list-inside">
            ${(item.prereqs || []).map(p => `<li>${escapeHtml(p)}</li>`).join('')}
          </ul>
        </div>

        <div class="space-y-1.5">
          <h3 class="text-xs font-semibold uppercase tracking-wider text-[var(--muted-foreground)]">Acceptance Criteria</h3>
          <ul class="space-y-1 text-xs text-[var(--foreground)] list-disc list-inside">
            ${(item.acceptance || []).map(a => `<li>${escapeHtml(a)}</li>`).join('')}
          </ul>
        </div>
      `;

      document.getElementById('detail-modal').classList.remove('hidden');
    }

    function closeDetail() {
      document.getElementById('detail-modal').classList.add('hidden');
    }

    function renderParked() {
      const section = document.getElementById('parked-section');
      if (!PARKED.length && !NOT_AGREED.length) {
        section.classList.add('hidden');
        return;
      }
      document.getElementById('parked-count').textContent = `${PARKED.length} items`;
      document.getElementById('parked-grid').innerHTML = PARKED.map(p => `
        <a href="${escapeHtml(issueUrl(p.repo, p.n, p.pr))}" target="_blank" rel="noopener noreferrer" class="p-3 rounded-xl bg-[var(--content)] border border-[var(--card-border)] hover:border-[var(--primary)] flex items-start justify-between gap-2">
          <div class="space-y-0.5 min-w-0">
            <div class="text-xs font-medium text-[var(--foreground)]">${escapeHtml(p.title)}</div>
            <div class="text-xs text-[var(--muted-foreground)]">${escapeHtml(p.repo)} · ${escapeHtml(p.note || '')}</div>
          </div>
          <span class="font-mono text-xs text-[var(--link)] shrink-0">#${p.n} ↗</span>
        </a>
      `).join('');

      document.getElementById('not-agreed-list').innerHTML = NOT_AGREED.map(n => `
        <div class="p-3 rounded-xl border border-[var(--border)] bg-[var(--content)] flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div class="text-xs text-[var(--muted-foreground)]">
            <span class="font-semibold text-[var(--error)]">Explicitly not agreed:</span>
            <span>${escapeHtml(n.repo)} #${n.n} — ${escapeHtml(n.title)}</span>
          </div>
          <a href="${escapeHtml(issueUrl(n.repo, n.n, n.pr))}" target="_blank" rel="noopener noreferrer" class="text-xs font-medium text-[var(--link)] hover:underline whitespace-nowrap">
            View #${n.n} ↗
          </a>
        </div>
      `).join('');
    }

    function render() {
      renderStats();
      const root = document.getElementById('roadmap-root');
      if (state.view === 'train') root.innerHTML = renderTrain();
      else if (state.view === 'board') root.innerHTML = renderBoard();
      else root.innerHTML = renderTable();

      root.querySelectorAll('[data-toggle-stage]').forEach(btn => {
        btn.addEventListener('click', () => {
          const id = btn.dataset.toggleStage;
          state.expanded[id] = !isStageExpanded(id);
          render();
        });
      });

      root.querySelectorAll('[data-item]').forEach(el => {
        el.addEventListener('click', () => openDetail(el.dataset.stage, el.dataset.item));
        el.addEventListener('keydown', e => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            openDetail(el.dataset.stage, el.dataset.item);
          }
        });
      });

      document.querySelectorAll('.view-btn').forEach(btn => {
        btn.classList.toggle('view-btn-active', btn.dataset.view === state.view);
      });
      document.querySelectorAll('.repo-chip').forEach(btn => {
        btn.classList.toggle('chip-active', btn.dataset.repo === state.repo);
      });
      document.querySelectorAll('.owner-chip').forEach(btn => {
        btn.classList.toggle('chip-active', btn.dataset.owner === state.owner);
      });
      document.getElementById('expand-controls').classList.toggle('hidden', state.view !== 'train');
      document.getElementById('toggle-merged').textContent = state.hideMerged ? 'Show done' : 'Hide done';
    }

    renderHeader();
    renderFilterChips();
    renderRail();
    renderParked();
    render();

    // Wire static events
    document.querySelectorAll('.view-btn').forEach(btn => {
      btn.addEventListener('click', () => { state.view = btn.dataset.view; render(); });
    });
    document.getElementById('search-input').addEventListener('input', e => {
      state.search = e.target.value;
      render();
    });
    document.getElementById('btn-expand-all').addEventListener('click', () => {
      STAGES.forEach(s => { state.expanded[s.id] = true; });
      render();
    });
    document.getElementById('btn-collapse-all').addEventListener('click', () => {
      state.expanded = {};
      state.repo = 'All';
      state.owner = 'All';
      state.search = '';
      document.getElementById('search-input').value = '';
      render();
    });
    document.getElementById('toggle-merged').addEventListener('click', () => {
      state.hideMerged = !state.hideMerged;
      render();
    });
    document.getElementById('parked-toggle').addEventListener('click', () => {
      const panel = document.getElementById('parked-panel');
      const expanded = panel.classList.toggle('hidden') === false;
      document.getElementById('parked-toggle').setAttribute('aria-expanded', String(expanded));
      document.getElementById('parked-chevron').textContent = expanded ? 'Hide ▲' : 'Show ▼';
    });
    document.getElementById('modal-close').addEventListener('click', closeDetail);
    document.getElementById('detail-modal').addEventListener('click', e => {
      if (e.target.id === 'detail-modal') closeDetail();
    });
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape') closeDetail();
    });
  </script>
</body>
</html>
"""


def print_script_report(
    status: str,
    exit_code: int,
    summary: str,
    next_steps: list[str],
    *,
    suppress: bool = False,
) -> None:
    """Print standardized SCRIPT REPORT footer unless suppressed."""
    if suppress:
        return
    print()
    print("=== SCRIPT REPORT ===")
    print(f"Status: {status} (exit {exit_code})")
    print(f"Summary: {summary}")
    print("Consider next (for agent):")
    for step in next_steps:
        print(f"- {step}")


def extract_roadmap_json(text: str) -> dict[str, Any]:
    """Extract and validate the roadmap-v1 JSON payload from JSON or Markdown text."""
    stripped = text.lstrip()
    if stripped.startswith("{"):
        try:
            data = json.loads(text)
            if isinstance(data, dict) and data.get("schema") == "roadmap-v1":
                validate_roadmap(data)
                return data
        except json.JSONDecodeError:
            pass

    for match in FENCE_RE.finditer(text):
        candidate = match.group(2).strip()
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("schema") == "roadmap-v1":
            validate_roadmap(data)
            return data

    raise ValueError("No valid fenced `roadmap-v1` JSON block found.")


def validate_roadmap(data: dict[str, Any]) -> None:
    """Validate minimal structural invariants of a roadmap-v1 payload."""
    if data.get("schema") != "roadmap-v1":
        raise ValueError("Payload schema must be 'roadmap-v1'.")
    stages = data.get("stages")
    if not isinstance(stages, list) or not stages:
        raise ValueError("Payload 'stages' must be a non-empty list.")


def parse_issue_spec(spec: str) -> tuple[str, int]:
    """Parse '<owner>/<repo>#<number>' into ('owner/repo', number)."""
    match = ISSUE_SPEC_RE.match(spec.strip())
    if not match:
        raise ValueError(
            f"Invalid --issue format '{spec}'. Expected '<owner>/<repo>#<number>'."
        )
    return match.group(1), int(match.group(2))


def resolve_full_repo(repo: str, default_owner: str) -> str:
    """Resolve short repo name to 'owner/repo' using default_owner when needed."""
    if "/" in repo:
        return repo
    if default_owner:
        return f"{default_owner}/{repo}"
    return repo


def ref_url(full_repo: str, num: int, is_pr: bool = False) -> str:
    """Return canonical GitHub issue or pull request URL."""
    kind = "pull" if is_pr else "issues"
    return f"https://github.com/{full_repo}/{kind}/{num}"


def fetch_issue_body(
    issue_spec: str, runner: Any = subprocess.run
) -> tuple[str, int, str]:
    """Fetch canonical GitHub issue body via `gh issue view`."""
    owner_repo, num = parse_issue_spec(issue_spec)
    proc = runner(
        [
            "gh",
            "issue",
            "view",
            str(num),
            "--repo",
            owner_repo,
            "--json",
            "body",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"gh issue view failed for {owner_repo}#{num}: {err}")
    parsed = json.loads(proc.stdout)
    body = parsed.get("body")
    if not isinstance(body, str) or not body.strip():
        raise ValueError(f"Issue {owner_repo}#{num} returned an empty body.")
    return owner_repo, num, body


def _collect_refs(payload: dict[str, Any], default_owner: str) -> dict[str, set[int]]:
    """Group unique issue/PR numbers by full 'owner/repo'."""
    by_repo: dict[str, set[int]] = {}
    for stage in payload.get("stages", []):
        for item in stage.get("items", []):
            repo = resolve_full_repo(item.get("repo", ""), default_owner)
            if "/" not in repo:
                continue
            for ref in item.get("refs", []):
                num = ref.get("n")
                if isinstance(num, int) and num > 0:
                    by_repo.setdefault(repo, set()).add(num)
    return by_repo


def _query_graphql_chunk(
    owner: str, name: str, nums: list[int], runner: Any
) -> dict[int, dict[str, Any]]:
    """Batch-fetch issueOrPullRequest state/merged via GitHub GraphQL API."""
    if not (REPO_TOKEN_RE.match(owner) and REPO_TOKEN_RE.match(name)):
        raise ValueError(f"Unsafe repository identifier: {owner}/{name}")
    fields = "\n".join(
        f"r{n}: issueOrPullRequest(number: {n}) "
        "{ __typename ... on Issue { state } ... on PullRequest { state merged } }"
        for n in nums
    )
    query = f'query {{ repository(owner: "{owner}", name: "{name}") {{\n{fields}\n}} }}'
    proc = runner(
        ["gh", "api", "graphql", "-f", f"query={query}"],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "graphql failed").strip())
    data = json.loads(proc.stdout)
    repo_obj = (data.get("data") or {}).get("repository")
    if repo_obj is None:
        raise RuntimeError("Missing repository object in GraphQL response.")
    if not isinstance(repo_obj, dict):
        raise TypeError("Repository object in GraphQL response must be a dict.")
    out: dict[int, dict[str, Any]] = {}
    for n in nums:
        node = repo_obj.get(f"r{n}")
        if not isinstance(node, dict):
            continue
        state = str(node.get("state") or "").upper()
        merged = bool(node.get("merged", False))
        closed = merged or state in {"CLOSED", "MERGED"}
        out[n] = {"closed": closed, "state": state, "merged": merged}
    return out


def fetch_live_ref_statuses(
    payload: dict[str, Any],
    *,
    default_owner: str = "",
    runner: Any = subprocess.run,
) -> tuple[dict[tuple[str, int], dict[str, Any]], list[str]]:
    """Fetch live open/closed/merged status per unique ref without crashing on failures."""
    owner_repo = str(payload.get("owner_repo") or "")
    resolved_owner = default_owner or (
        owner_repo.split("/", 1)[0] if "/" in owner_repo else ""
    )
    by_repo = _collect_refs(payload, resolved_owner)
    statuses: dict[tuple[str, int], dict[str, Any]] = {}
    warnings: list[str] = []

    for full_repo, num_set in sorted(by_repo.items()):
        owner, name = full_repo.split("/", 1)
        nums = sorted(num_set)
        for idx in range(0, len(nums), GRAPHQL_CHUNK_SIZE):
            chunk = nums[idx : idx + GRAPHQL_CHUNK_SIZE]
            try:
                chunk_res = _query_graphql_chunk(owner, name, chunk, runner)
                for n, info in chunk_res.items():
                    statuses[(full_repo, n)] = info
            except Exception as exc:  # noqa: BLE001
                warnings.append(
                    f"Live lookup skipped for {full_repo} batch ({len(chunk)} refs): {exc}"
                )
    return statuses, warnings


def apply_live_statuses(
    payload: dict[str, Any],
    statuses: dict[tuple[str, int], dict[str, Any]],
    *,
    default_owner: str = "",
) -> tuple[dict[str, Any], int]:
    """Return updated payload copy with auto-done status applied when all refs closed/merged."""
    updated = copy.deepcopy(payload)
    owner_repo = str(updated.get("owner_repo") or "")
    resolved_owner = default_owner or (
        owner_repo.split("/", 1)[0] if "/" in owner_repo else ""
    )
    auto_done_count = 0

    for stage in updated.get("stages", []):
        for item in stage.get("items", []):
            full_repo = resolve_full_repo(item.get("repo", ""), resolved_owner)
            refs = item.get("refs") or []
            all_resolved = bool(refs)
            all_closed = bool(refs)
            for ref in refs:
                n = ref.get("n")
                info = statuses.get((full_repo, n)) if isinstance(n, int) else None
                if info is None:
                    all_resolved = False
                    all_closed = False
                else:
                    ref["closed"] = bool(info.get("closed"))
                    if not ref["closed"]:
                        all_closed = False
            if item.get("status") != "done" and all_resolved and all_closed:
                item["status"] = "done"
                item["auto_done"] = True
                auto_done_count += 1

    stage_done = {
        s.get("id"): all(i.get("status") == "done" for i in s.get("items", []))
        for s in updated.get("stages", [])
        if s.get("items")
    }
    for milestone in updated.get("milestones", []):
        mid = milestone.get("id")
        if stage_done.get(mid):
            milestone["state"] = "done"

    return updated, auto_done_count


def find_next_stage(
    payload: dict[str, Any], *, default_owner: str = ""
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Find the first stage containing any non-done items."""
    owner_repo = str(payload.get("owner_repo") or "")
    resolved_owner = default_owner or (
        owner_repo.split("/", 1)[0] if "/" in owner_repo else ""
    )
    for stage in payload.get("stages", []):
        outstanding = [
            item for item in stage.get("items", []) if item.get("status") != "done"
        ]
        if not outstanding:
            continue
        stage_summary = {
            "id": stage.get("id"),
            "code": stage.get("code"),
            "title": stage.get("title"),
            "subtitle": stage.get("subtitle"),
            "tag": stage.get("tag"),
            "covers": stage.get("covers", []),
        }
        next_items: list[dict[str, Any]] = []
        for item in outstanding:
            full_repo = resolve_full_repo(item.get("repo", ""), resolved_owner)
            enriched_refs = []
            for ref in item.get("refs", []):
                n = ref.get("n")
                is_pr = bool(ref.get("pr", False))
                enriched_refs.append(
                    {
                        "n": n,
                        "pr": is_pr,
                        "closed": bool(ref.get("closed", False)),
                        "url": ref_url(full_repo, n, is_pr)
                        if isinstance(n, int)
                        else "",
                    }
                )
            next_items.append(
                {
                    "id": item.get("id"),
                    "repo": item.get("repo"),
                    "full_repo": full_repo,
                    "kind": item.get("kind"),
                    "status": item.get("status"),
                    "owners": item.get("owners", []),
                    "title": item.get("title"),
                    "summary": item.get("summary"),
                    "prereqs": item.get("prereqs", []),
                    "acceptance": item.get("acceptance", []),
                    "refs": enriched_refs,
                }
            )
        return stage_summary, next_items
    return None, []


def build_font_css(
    font_sans_path: str | None = None, font_mono_path: str | None = None
) -> str:
    """Build inline @font-face CSS from optional local .woff2 font files."""
    rules: list[str] = []
    if font_sans_path:
        path = Path(font_sans_path)
        if not path.is_file():
            raise FileNotFoundError(f"Sans font file not found: {path}")
        b64 = base64.b64encode(path.read_bytes()).decode("ascii")
        rules.append(
            "@font-face {\n"
            "  font-family: 'RoadmapSans';\n"
            f"  src: url('data:font/woff2;base64,{b64}') format('woff2');\n"
            "  font-weight: 100 900;\n"
            "  font-style: normal;\n"
            "  font-display: swap;\n"
            "}\n"
            "body { font-family: 'RoadmapSans', system-ui, -apple-system, sans-serif; }"
        )
    if font_mono_path:
        path = Path(font_mono_path)
        if not path.is_file():
            raise FileNotFoundError(f"Mono font file not found: {path}")
        b64 = base64.b64encode(path.read_bytes()).decode("ascii")
        rules.append(
            "@font-face {\n"
            "  font-family: 'RoadmapMono';\n"
            f"  src: url('data:font/woff2;base64,{b64}') format('woff2');\n"
            "  font-weight: 100 900;\n"
            "  font-style: normal;\n"
            "  font-display: swap;\n"
            "}\n"
            ".font-mono, code, pre { font-family: 'RoadmapMono', ui-monospace, SFMono-Regular, Menlo, monospace; }"
        )
    return "\n".join(rules)


def render_html(
    payload: dict[str, Any],
    *,
    font_sans_path: str | None = None,
    font_mono_path: str | None = None,
) -> str:
    """Embed roadmap-v1 JSON and optional inline WOFF2 fonts into HTML template."""
    data = dict(payload)
    if not data.get("generated_at") or not data.get("updated_label"):
        generated_at, updated_label = current_timestamps()
        data.setdefault("generated_at", generated_at)
        data.setdefault("updated_label", updated_label)
    header = data.get("header") or {}
    page_title = str(
        header.get("page_title") or header.get("title") or "Completion Roadmap"
    )
    font_css = build_font_css(font_sans_path, font_mono_path)
    safe_json = (
        json.dumps(data, ensure_ascii=False)
        .replace("</", "<\\/")
        .replace("<!--", "<\\!--")
    )
    return (
        HTML_TEMPLATE.replace("__PAGE_TITLE__", html.escape(page_title))
        .replace("__FONT_CSS__", font_css)
        .replace("__ROADMAP_JSON__", safe_json)
    )


def current_timestamps() -> tuple[str, str]:
    """Return (ISO 8601 local timestamp, human-readable header stamp)."""
    now_local = datetime.now().astimezone()
    generated_at = now_local.isoformat(timespec="seconds")
    tz_part = now_local.strftime("%Z").strip()
    suffix = f" {tz_part}" if tz_part else ""
    updated_label = (
        f"Updated {now_local.day} {now_local.strftime('%b %Y, %H:%M')}{suffix}"
    )
    return generated_at, updated_label


def format_next_block(
    next_stage: dict[str, Any] | None, next_items: list[dict[str, Any]]
) -> str:
    """Format human-readable outstanding stage and items for `--next`."""
    if not next_stage:
        return "Next stage: All roadmap stages are marked done."
    lines = [
        f"Next stage: {next_stage.get('code')} — {next_stage.get('title')} ({len(next_items)} outstanding)"
    ]
    if next_stage.get("subtitle"):
        lines.append(f"  {next_stage['subtitle']}")
    for idx, item in enumerate(next_items, 1):
        owners = ", ".join(item.get("owners") or []) or "Unassigned"
        lines.append(
            f"  {idx}. [{item.get('repo')}] {item.get('title')} "
            f"(status={item.get('status')}, owners={owners})"
        )
        urls = [r["url"] for r in item.get("refs", []) if r.get("url")]
        if urls:
            lines.append(f"     Links: {', '.join(urls)}")
        prereqs = item.get("prereqs") or []
        if prereqs:
            lines.append(f"     Prereqs: {'; '.join(prereqs)}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser."""
    parser = argparse.ArgumentParser(
        description="Render a roadmap-v1 GitHub issue or JSON file to standalone HTML."
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--issue",
        help="Canonical GitHub issue in '<owner>/<repo>#<number>' format.",
    )
    source.add_argument(
        "--input",
        help="Local JSON or Markdown file containing a roadmap-v1 payload.",
    )
    parser.add_argument(
        "--out",
        default="roadmap.html",
        help="Output HTML file path (default: roadmap.html).",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Skip live `gh` issue/PR status lookups.",
    )
    parser.add_argument(
        "--next",
        action="store_true",
        help="Print the first stage with remaining non-done workstreams/gates.",
    )
    parser.add_argument(
        "--font-sans",
        help="Optional local .woff2 font file to embed as inline @font-face for body text.",
    )
    parser.add_argument(
        "--font-mono",
        help="Optional local .woff2 font file to embed as inline @font-face for monospace text.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit compact JSON output and suppress SCRIPT REPORT.",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress stdout report and SCRIPT REPORT footer.",
    )
    return parser


def run(args: argparse.Namespace, runner: Any = subprocess.run) -> dict[str, Any]:
    """Execute extraction, optional live GitHub refresh, HTML render, and next detection."""
    default_owner = ""
    if args.issue:
        owner_repo, _, body = fetch_issue_body(args.issue, runner=runner)
        default_owner = owner_repo.split("/", 1)[0]
        payload = extract_roadmap_json(body)
        if not payload.get("owner_repo"):
            payload["owner_repo"] = owner_repo
    else:
        raw = Path(args.input).read_text(encoding="utf-8")
        payload = extract_roadmap_json(raw)
        owner_repo = str(payload.get("owner_repo") or "")
        if "/" in owner_repo:
            default_owner = owner_repo.split("/", 1)[0]

    warnings: list[str] = []
    auto_done_count = 0
    if not args.offline:
        statuses, warnings = fetch_live_ref_statuses(
            payload, default_owner=default_owner, runner=runner
        )
        payload, auto_done_count = apply_live_statuses(
            payload, statuses, default_owner=default_owner
        )

    generated_at, updated_label = current_timestamps()
    payload["generated_at"] = generated_at
    payload["updated_label"] = updated_label

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        render_html(
            payload,
            font_sans_path=getattr(args, "font_sans", None),
            font_mono_path=getattr(args, "font_mono", None),
        ),
        encoding="utf-8",
    )

    stages = payload.get("stages", [])
    items_total = sum(len(s.get("items", [])) for s in stages)
    items_done = sum(
        1 for s in stages for i in s.get("items", []) if i.get("status") == "done"
    )
    stages_remaining = sum(
        1 for s in stages if any(i.get("status") != "done" for i in s.get("items", []))
    )
    next_stage, next_items = find_next_stage(payload, default_owner=default_owner)

    return {
        "status": "OK",
        "generated_at": generated_at,
        "updated_label": updated_label,
        "out_path": str(out_path),
        "stages_total": len(stages),
        "stages_remaining": stages_remaining,
        "items_total": items_total,
        "items_done": items_done,
        "auto_done_count": auto_done_count,
        "warnings": warnings,
        "next_stage": next_stage,
        "next_items": next_items,
    }


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = run(args)
        if args.json:
            print(json.dumps(result, ensure_ascii=False))
            return 0

        if args.next and not args.quiet:
            print(format_next_block(result["next_stage"], result["next_items"]))
        elif not args.quiet:
            print(f"Rendered roadmap HTML to {result['out_path']}")

        if result["warnings"] and not args.quiet:
            for warn in result["warnings"]:
                print(f"Warning: {warn}", file=sys.stderr)

        next_stage = result["next_stage"]
        next_label = (
            f"{next_stage['code']} ({len(result['next_items'])} items)"
            if next_stage
            else "all done"
        )
        summary = (
            f"out={result['out_path']}, stages_left={result['stages_remaining']}/{result['stages_total']}, "
            f"done={result['items_done']}/{result['items_total']}, auto_done={result['auto_done_count']}, "
            f"next={next_label}"
        )
        next_steps = [
            f"Open or link {result['out_path']} for the interactive roadmap viewer.",
        ]
        if next_stage:
            next_steps.append(
                f"Share {next_stage['code']} items and ask the user to reply 'go' to start."
            )
        print_script_report("OK", 0, summary, next_steps, suppress=args.quiet)
        return 0
    except Exception as exc:  # noqa: BLE001
        if args.json:
            print(json.dumps({"status": "FAIL", "error": str(exc)}, ensure_ascii=False))
        elif not args.quiet:
            print(f"Error: {exc}", file=sys.stderr)
            print_script_report(
                "FAIL",
                1,
                f"render_roadmap failed: {exc}",
                [
                    "Verify the --issue/--input source and gh authentication, then retry."
                ],
                suppress=False,
            )
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
