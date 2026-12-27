/* Station page (spec 7.8, 7.9, 10.8, 10.9). Vanilla JS, no libraries, no reloads. */
(function () {
    'use strict';

    var body = document.body;
    var TOKEN = body.getAttribute('data-token');
    var DISPLAY_ONLY = body.getAttribute('data-display-only') === '1';
    var BASE = '/work/station/' + encodeURIComponent(TOKEN);
    var REFRESH_MS = 10000;          // spec 7.8: fetch every 10 s, never reload
    var STRINGS = JSON.parse(document.getElementById('wo-strings').textContent || '{}');

    var state = {
        data: null,            // last good payload
        serverOffset: 0,       // server clock minus device clock, in ms
        seen: {},              // step ids already announced in this page session (spec 7.8)
        lastBeep: {},          // station id -> ms timestamp of its last beep
        waitingBeep: {},       // station id -> true while its next beep waits for the interval
        loaded: false,         // false until the first data: existing work is not new work
        audioOk: false,
        open: {},              // ids of the menus the user opened, kept across refreshes
        queue: [],
        beeping: false,
        audioCtx: null
    };
    var beepIntervalMs = 10000;      // spec 5.7 default; replaced by the configured value on each refresh
    var DOUBLE_TAP_MS = 500;
    var sending = {};                // step id -> true until its tap is answered and the cards are drawn again
    var lastDone = 0;                // ms timestamp of the last tap on "Done"

    // ----- helpers ---------------------------------------------------------

    function el(tag, attrs, children) {
        var node = document.createElement(tag);
        Object.keys(attrs || {}).forEach(function (key) {
            if (key === 'className') { node.className = attrs[key]; }
            else if (key === 'onclick') { node.addEventListener('click', attrs[key]); }
            else if (attrs[key] !== false && attrs[key] !== null && attrs[key] !== undefined) {
                node.setAttribute(key, attrs[key]);
            }
        });
        (children || []).forEach(function (child) {
            if (child === null || child === undefined || child === false) { return; }
            node.appendChild(typeof child === 'string' ? document.createTextNode(child) : child);
        });
        return node;
    }

    function text(key) { return STRINGS[key] || key; }

    function nowMs() { return Date.now() + state.serverOffset; }

    // "in 3 hours" or "2 hours ago", with the plurals of the page's language and Latin digits (spec 15.1).
    // As "3:20" the time left was read as a time of day.
    var inWords = new Intl.RelativeTimeFormat(document.documentElement.lang.replace('_', '-') + '-u-nu-latn');

    function remaining(pickup) {
        if (!pickup) { return ''; }
        var minutes = Math.trunc((Date.parse(pickup.replace(' ', 'T') + 'Z') - nowMs()) / 60000);
        if (Math.abs(minutes) < 60) { return inWords.format(minutes, 'minute'); }
        var hours = Math.trunc(minutes / 60);
        if (Math.abs(hours) < 24) { return inWords.format(hours, 'hour'); }
        return inWords.format(Math.trunc(hours / 24), 'day');
    }

    function urgencyClass(urgency) {
        return 'wo-urgency-' + (urgency || 'later');
    }

    function request(action, payload) {
        return fetch(BASE + '/' + action, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload || {}),
            credentials: 'same-origin'
        }).then(function (response) {
            return response.json().then(function (json) {
                if (!response.ok) { throw new Error(json.error || String(response.status)); }
                return json;
            });
        });
    }

    // ----- audio (spec 7.8, 10.9) ------------------------------------------

    function unlockAudio() {
        var Ctx = window.AudioContext || window.webkitAudioContext;
        if (!Ctx) { return Promise.resolve(false); }
        state.audioCtx = state.audioCtx || new Ctx();
        return state.audioCtx.resume().then(function () {
            return state.audioCtx.state === 'running';
        }, function () { return false; });
    }

    function beep() {
        var ctx = state.audioCtx;
        if (!ctx || ctx.state !== 'running') { return; }
        var osc = ctx.createOscillator();
        var gain = ctx.createGain();
        osc.frequency.value = 880;
        gain.gain.setValueAtTime(0.25, ctx.currentTime);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start();
        osc.stop(ctx.currentTime + 0.16);
    }

    // One beep pattern after another, never overlapping (spec 7.8).
    function playQueue() {
        if (state.beeping || !state.queue.length) { return; }
        state.beeping = true;
        (function next() {
            var item = state.queue.shift();
            if (!item) { state.beeping = false; return; }
            if (item.pause) { setTimeout(next, item.pause); return; }
            beep();
            setTimeout(next, 260);
        })();
    }

    function beepStation(station) {
        if (!state.audioOk) { return; }
        state.lastBeep[station.id] = Date.now();
        for (var i = 0; i < station.beep_count; i++) { state.queue.push({}); }
        state.queue.push({ pause: 500 });                    // gap before the next station
        playQueue();
    }

    // New work inside the interval beeps when the interval ends: late, but never lost (spec 7.8).
    function announceStation(station) {
        var wait = (state.lastBeep[station.id] || 0) + beepIntervalMs - Date.now();
        if (wait <= 0) { beepStation(station); return; }
        if (state.waitingBeep[station.id]) { return; }
        state.waitingBeep[station.id] = true;
        setTimeout(function () {
            state.waitingBeep[station.id] = false;
            beepStation(station);
        }, wait);
    }

    function announceNewSteps(stations) {
        stations.forEach(function (station) {
            var fresh = station.ready_step_ids.filter(function (id) { return !state.seen[id]; });
            if (!fresh.length) { return; }
            fresh.forEach(function (id) { state.seen[id] = true; });
            if (!state.loaded) { return; }
            flash('[data-station="' + station.id + '"]');
            fresh.forEach(function (id) { flash('[data-step="' + id + '"]'); });
            announceStation(station);
        });
        state.loaded = true;
    }

    // ----- rendering -------------------------------------------------------

    function flash(selector) {
        var node = document.querySelector(selector);
        if (!node) { return; }
        node.classList.add('wo-flash');
        setTimeout(function () { node.classList.remove('wo-flash'); }, 2000);
    }

    function renderStations(data) {
        var bar = document.getElementById('wo-stations');
        bar.innerHTML = '';
        var own = data.device.station_ids;
        data.stations.forEach(function (station) {
            var classes = ['wo-station'];
            if (station.problem || station.late) { classes.push('wo-alert'); }
            if (own.indexOf(station.id) !== -1) { classes.push('wo-own'); }
            if (DISPLAY_ONLY) { classes.push('wo-big'); }
            bar.appendChild(el('div', {
                className: classes.join(' '),
                'data-station': station.id
            }, [
                el('span', { className: 'wo-station-name' }, [station.name]),
                el('span', { className: 'wo-station-count' }, [String(station.ready_count)])
            ]));
        });
    }

    function copyText(value) {
        var area = document.createElement('textarea');
        area.value = value;
        area.setAttribute('readonly', '');
        area.style.position = 'fixed';
        area.style.opacity = '0';
        document.body.appendChild(area);
        area.select();
        var ok = false;
        try { ok = document.execCommand('copy'); } catch (err) { ok = false; }
        document.body.removeChild(area);
        if (!ok) { window.prompt(text('copy'), value); }   // manual copy fallback over plain HTTP
    }

    function copyButton(value) {
        return el('button', {
            type: 'button', className: 'wo-copy',
            onclick: function () { copyText(value); }
        }, [text('copy')]);
    }

    // ----- the picture of the design (the shop's request of 19/12/2026) ------------------

    function imageUrl(card, size) {
        // The version changes with the picture, so the browser keeps it between refreshes until then.
        return BASE + '/image/' + card.id + '?size=' + size + '&v=' + encodeURIComponent(card.image);
    }

    // On the body, not in the cards: the cards are drawn again on every refresh, the open picture stays.
    function closeZoom() {
        var box = document.getElementById('wo-zoom');
        if (box) { box.parentNode.removeChild(box); }
    }

    function showZoom(url) {
        closeZoom();
        document.body.appendChild(el('div', {
            id: 'wo-zoom', className: 'wo-zoom', role: 'dialog', 'aria-label': text('close'), onclick: closeZoom
        }, [el('img', { src: url, alt: '' })]));
    }

    document.addEventListener('keydown', function (ev) {
        if (ev.key === 'Escape') { closeZoom(); }
    });

    function thumbButton(card) {
        return el('button', {
            type: 'button', className: 'wo-thumb', title: text('show_larger'), 'aria-label': text('show_larger'),
            onclick: function () { showZoom(imageUrl(card, 'full')); }
        }, [el('img', { src: imageUrl(card, 'small'), alt: '' })]);
    }

    // The cards are drawn again on every refresh, so an open menu is remembered by its key.
    function menu(key, className, label) {
        var box = el('details', { className: className, open: state.open[key] ? '' : null }, [
            el('summary', {}, [label])
        ]);
        box.addEventListener('toggle', function () { state.open[key] = box.open; });
        return box;
    }

    function problemMenu(card) {
        var reasons = ['wrong_file', 'missing_material', 'machine_fault', 'other'];
        var box = menu('problem-' + card.id, 'wo-problem-menu', text('problem'));
        reasons.forEach(function (key) {
            box.appendChild(el('button', {
                type: 'button', className: 'wo-reason',
                onclick: function () { doAction('problem', card.id, text(key)); }
            }, [text(key)]));
        });
        return box;
    }

    function stepCard(card) {
        var header = [
            el('div', { className: 'wo-headline' }, [
                el('span', { className: 'wo-number' }, [card.order_number]),
                card.urgent ? el('span', { className: 'wo-badge wo-badge-urgent' }, [text('urgent')]) : null,
                card.is_sample ? el('span', { className: 'wo-badge' }, [text('sample')]) : null,
                el('span', { className: 'wo-version' }, [text('ticket_version') + ' ' + card.ticket_version])
            ]),
            el('div', { className: 'wo-item' }, [card.item + ' × ' + card.qty]),
            // A customer named by a phone number: the number reads left to right, also in Arabic.
            card.customer ? el('div', { className: 'wo-customer' }, [el('span', { dir: 'auto' }, [card.customer])]) : null,
            state.data.device.station_ids.length > 1
                ? el('div', { className: 'wo-station-label' }, [card.station]) : null,
            el('div', { className: 'wo-pickup ' + urgencyClass(card.urgency) }, [
                card.pickup ? (card.pickup_text + ' · ' + remaining(card.pickup)) : ''
            ])
        ];
        var details = [];
        if (card.next && card.next.length) {
            details.push(el('div', {}, [text('next') + ': ' + card.next.join(', ')]));
        } else {
            details.push(el('div', {}, [text('last_step')]));
        }
        if (card.parallel_with && card.parallel_with.length) {
            details.push(el('div', {}, [text('in_parallel_with') + ': ' + card.parallel_with.join(', ')]));
        }
        if (card.note) {
            details.push(el('div', { className: 'wo-note' }, [el('b', {}, [text('note')]), ' ' + card.note]));
        }
        if (card.file_path || card.image) {
            details.push(el('div', { className: 'wo-file' }, [
                card.image ? thumbButton(card) : null,
                card.file_path ? el('code', {}, [card.file_path]) : null,
                card.file_path ? copyButton(card.file_path) : null
            ]));
        }
        var actions = [];
        if (card.state === 'ready') {
            actions.push(el('button', {
                type: 'button', className: 'wo-big-button wo-done',
                onclick: function () { doAction('done', card.id); }
            }, [text('done')]));
            actions.push(problemMenu(card));
        } else {
            actions.push(el('div', { className: 'wo-problem' }, [card.problem_reason || text('problem')]));
        }
        return el('article', {
            className: 'wo-card ' + (card.state === 'problem' ? 'wo-card-problem ' : '') + urgencyClass(card.urgency),
            'data-step': card.id
        }, [
            el('div', { className: 'wo-job' }, header),
            el('div', { className: 'wo-details' }, details),
            el('div', { className: 'wo-actions' }, actions)
        ]);
    }

    function renderCards(data) {
        var main = document.getElementById('wo-main');
        main.innerHTML = '';
        if (DISPLAY_ONLY) { return; }
        var work = data.own_steps.filter(function (c) { return c.state === 'ready' || c.state === 'problem'; });
        work.sort(function (a, b) {
            if (a.urgent !== b.urgent) { return a.urgent ? -1 : 1; }
            return (a.pickup || '').localeCompare(b.pickup || '');
        });
        // Finished less than 60 s ago: the server lists the steps that can still be undone (spec 6.1).
        data.undo_steps.forEach(function (step) {
            main.appendChild(el('div', { className: 'wo-undo-row' }, [
                el('span', {}, ['✅ ' + step.order_number + ' · ' + step.item + ' · ' + step.station]),
                el('button', {
                    type: 'button', className: 'wo-undo',
                    onclick: function () { doAction('undo', step.id); }
                }, [text('undo')])
            ]));
        });
        main.appendChild(el('h2', {}, [text('your_work')]));
        work.forEach(function (card) { main.appendChild(stepCard(card)); });
        var waiting = data.own_steps.filter(function (c) { return c.state === 'waiting'; });
        if (waiting.length) {
            var coming = menu('coming', 'wo-coming', text('coming_up') + ' (' + waiting.length + ')');
            waiting.forEach(function (card) {
                coming.appendChild(el('div', { className: 'wo-waiting' }, [
                    card.order_number + ' · ' + card.item + ' — ' + text('waiting_for') + ': ' + card.waiting_for.join(', ')
                ]));
            });
            main.appendChild(coming);
        }
    }

    function updateTitle(data) {
        var own = data.device.station_ids;
        var ownStations = data.stations.filter(function (s) { return own.indexOf(s.id) !== -1; });
        var count = ownStations.reduce(function (total, s) { return total + s.ready_count; }, 0);
        var label = ownStations.map(function (s) { return s.name; }).join(', ') || text('title');
        document.title = '(' + count + ') ' + label;
    }

    function render(data) {
        state.data = data;
        beepIntervalMs = data.beep_interval_seconds * 1000;  // 0: every new step beeps at once
        renderStations(data);
        renderCards(data);
        updateTitle(data);
        announceNewSteps(data.stations);
    }

    // ----- actions ---------------------------------------------------------

    function showBanner(id, message) {
        var banner = document.getElementById(id);
        banner.textContent = message;
        banner.hidden = false;
    }

    function hideBanner(id) { document.getElementById(id).hidden = true; }

    // A double tap is one tap (the check of 24/12/2026): its second half got an error, or finished the next card,
    // which moves up when the first one leaves.
    function isSecondTap(action, stepId) {
        var previous = lastDone;
        if (action === 'done') { lastDone = Date.now(); }
        return Boolean(sending[stepId]) || (action === 'done' && lastDone - previous < DOUBLE_TAP_MS);
    }

    function doAction(action, stepId, reason) {
        if (isSecondTap(action, stepId)) { return; }
        sending[stepId] = true;
        var payload = { step_id: stepId };
        if (reason) { payload.reason = reason; }
        request(action, payload).then(refresh, function (err) {
            // A TypeError is fetch failing to reach the server; anything else is the server's own message.
            var message = err instanceof TypeError ? text('connection_lost') : err.message;
            return refresh().then(function () { showBanner('wo-banner-connection', message); });
        }).then(function () { delete sending[stepId]; });
    }

    function pingAudio() {
        request('ping', { audio_ok: state.audioOk }).catch(function () {});
    }

    // The browser can lock the sound again later, for example after sleep.
    function checkAudio() {
        var running = Boolean(state.audioCtx) && state.audioCtx.state === 'running';
        if (running !== state.audioOk) { setAudio(running); }
    }

    // ----- refresh ---------------------------------------------------------

    function refresh() {
        return fetch(BASE + '/data', { cache: 'no-store', credentials: 'same-origin' })
            .then(function (response) {
                if (!response.ok) { throw new Error(String(response.status)); }
                return response.json();
            })
            .then(function (data) {
                state.serverOffset = Date.parse(data.server_now.replace(' ', 'T') + 'Z') - Date.now();
                hideBanner('wo-banner-connection');
                checkAudio();
                render(data);
            })
            .catch(function () {
                // Keep the last data on screen and show the banner (spec 7.8).
                showBanner('wo-banner-connection', text('connection_lost'));
            });
    }

    // ----- start and sound -------------------------------------------------

    function setAudio(ok) {
        state.audioOk = ok;
        if (ok) { hideBanner('wo-banner-sound'); }
        else { showBanner('wo-banner-sound', text('tap_to_enable_sound')); }
        pingAudio();
    }

    function enableSound() {
        return unlockAudio().then(setAudio);
    }

    function start() {
        var overlay = document.getElementById('wo-start');
        overlay.style.display = 'none';
        if (!DISPLAY_ONLY && document.documentElement.requestFullscreen) {
            document.documentElement.requestFullscreen().catch(function () {});
        }
        enableSound();
    }

    document.getElementById('wo-start-btn').textContent = text('start');
    document.getElementById('wo-start-btn').addEventListener('click', start);
    document.getElementById('wo-banner-sound').addEventListener('click', enableSound);
    // Before "Start" the sound is locked: the server is told, so the manager sees the alert (spec 7.8).
    setAudio(false);
    refresh();
    setInterval(refresh, REFRESH_MS);
})();
