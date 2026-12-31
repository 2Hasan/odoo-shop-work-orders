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
        urgent: {},            // step id -> was it urgent when it was last ready
        alerts: {},            // the cashier's alerts already announced
        lastBeep: {},          // station id -> ms timestamp of its last beep
        waitingBeep: {},       // station id -> the timer of its next beep, while that waits for the interval
        loaded: false,         // false until the first data: existing work is not new work
        audioOk: false,
        open: {},              // ids of the menus the user opened, kept across refreshes
        queue: [],             // the sounds to play, one after another
        playing: false,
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

    // Each tone: its pitch at the start and at the end (Hz), how long it is, and the silence after it (seconds).
    // A station is a number of beeps (spec 7.8). Urgent work is an alarm that goes up like a siren, and the cashier's alert
    // is three notes, twice (the shop's request of 31/12/2026).
    var SIREN = [700, 1500, 0.6, 0.1];
    var NOTES = [[784, 784, 0.18, 0.04], [988, 988, 0.18, 0.04], [1319, 1319, 0.18, 0.2]];
    var BEEP = { wave: 'sine', volume: 0.25, tones: [[880, 880, 0.16, 0.1]] };
    var ALARM = { wave: 'square', volume: 0.5, tones: [SIREN, SIREN, SIREN] };
    var CALL = { wave: 'square', volume: 0.4, tones: NOTES.concat(NOTES) };

    // Returns how long it takes, in ms.
    function play(sound) {
        var ctx = state.audioCtx;
        if (!ctx || ctx.state !== 'running') { return 0; }
        var start = ctx.currentTime;
        var at = start;
        sound.tones.forEach(function (tone) {
            var osc = ctx.createOscillator();
            var gain = ctx.createGain();
            osc.type = sound.wave;
            osc.frequency.setValueAtTime(tone[0], at);
            osc.frequency.linearRampToValueAtTime(tone[1], at + tone[2]);
            gain.gain.setValueAtTime(sound.volume, at);
            osc.connect(gain);
            gain.connect(ctx.destination);
            osc.start(at);
            osc.stop(at + tone[2]);
            at += tone[2] + tone[3];
        });
        return (at - start) * 1000;
    }

    // One sound after another, never overlapping (spec 7.8).
    function enqueue(sounds) {
        if (!state.audioOk) { return; }
        state.queue = state.queue.concat(sounds);
        if (state.playing) { return; }
        state.playing = true;
        (function next() {
            var item = state.queue.shift();
            if (!item) { state.playing = false; return; }
            setTimeout(next, item.pause || play(item));
        })();
    }

    function beepStation(station) {
        clearTimeout(state.waitingBeep[station.id]);         // these beeps are also for what was waiting
        delete state.waitingBeep[station.id];
        if (!state.audioOk) { return; }
        state.lastBeep[station.id] = Date.now();
        var sounds = [];
        for (var i = 0; i < station.beep_count; i++) { sounds.push(BEEP); }
        enqueue(sounds.concat({ pause: 500 }));              // gap before the next station
    }

    // New work inside the interval beeps when the interval ends: late, but never lost (spec 7.8).
    function announceStation(station) {
        var wait = (state.lastBeep[station.id] || 0) + beepIntervalMs - Date.now();
        if (wait <= 0) { beepStation(station); return; }
        if (state.waitingBeep[station.id]) { return; }
        state.waitingBeep[station.id] = setTimeout(function () { beepStation(station); }, wait);
    }

    // What is new since the last refresh. Urgent work and the cashier's alerts are heard at once, before the beeps that say
    // which stations they are for. Other new work only beeps.
    function announceNews(stations) {
        var alarm = false;
        var call = false;
        var now = [];
        var soon = [];
        stations.forEach(function (station) {
            var isUrgent = function (id) { return station.urgent_step_ids.indexOf(id) !== -1; };
            var fresh = station.ready_step_ids.filter(function (id) { return !state.seen[id]; });
            var urgent = station.urgent_step_ids.filter(function (id) { return !state.urgent[id]; });
            var alerts = station.alert_keys.filter(function (key) { return !state.alerts[key]; });
            station.ready_step_ids.forEach(function (id) {
                state.seen[id] = true;
                state.urgent[id] = isUrgent(id);             // marked urgent once more, it is news again
            });
            alerts.forEach(function (key) { state.alerts[key] = true; });
            var steps = fresh.concat(urgent, alerts.map(function (key) { return key.split('-')[0]; }));
            if (!state.loaded || !steps.length) { return; }
            flash('[data-station="' + station.id + '"]');
            steps.forEach(function (id) { flash('[data-step="' + id + '"]'); });
            alarm = alarm || urgent.length > 0;
            call = call || alerts.length > 0;
            (urgent.length || alerts.length ? now : soon).push(station);
        });
        state.loaded = true;
        if (alarm) { enqueue([ALARM, { pause: 300 }]); }
        if (call) { enqueue([CALL, { pause: 300 }]); }
        now.forEach(beepStation);
        soon.forEach(announceStation);
    }

    // ----- rendering -------------------------------------------------------

    function flash(selector) {
        var node = document.querySelector(selector);
        if (!node) { return; }
        node.classList.add('wo-flash');
        setTimeout(function () { node.classList.remove('wo-flash'); }, 2000);
    }

    /** "Urgent", or "Urgent: 2" where it stands for several jobs. */
    function mark(className, key, count) {
        return el('span', { className: className }, [text(key) + (count ? ': ' + count : '')]);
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
                el('div', { className: 'wo-station-work' }, [
                    el('span', { className: 'wo-station-count' }, [String(station.ready_count)]),
                    el('div', { className: 'wo-station-marks' }, [
                        station.alert_count ? mark('wo-station-call', 'alert', station.alert_count) : null,
                        station.urgent_count ? mark('wo-station-urgent', 'urgent', station.urgent_count) : null
                    ])
                ])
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
        if (ev.key === 'Escape') { closeZoom(); closeAsk(); }
    });

    function thumbButton(card) {
        return el('button', {
            type: 'button', className: 'wo-thumb', title: text('show_larger'), 'aria-label': text('show_larger'),
            onclick: function () { showZoom(imageUrl(card, 'full')); }
        }, [el('img', { src: imageUrl(card, 'small'), alt: '' })]);
    }

    // The cards are drawn again on every refresh, so an open menu is remembered by its key.
    function menu(key, className, label, marks) {
        var box = el('details', { className: className, open: state.open[key] ? '' : null }, [
            el('summary', {}, [label].concat(marks || []))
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
                onclick: function () {
                    if (key === 'other') { askProblem(card); }
                    else { doAction('problem', card.id, text(key)); }
                }
            }, [text(key)]));
        });
        return box;
    }

    // ----- "Other": the worker writes what the problem is (the shop's request of 28/12/2026) -------

    function closeAsk() {
        var box = document.getElementById('wo-ask');
        if (box) { box.parentNode.removeChild(box); }
    }

    // On the body, not in the card: the cards are drawn again on every refresh, what is typed stays. It closes when
    // the problem is saved; until then the message is in it, so nothing has to be typed twice. A tap beside it does
    // not close it.
    function askProblem(card) {
        closeAsk();
        var field = el('textarea', { id: 'wo-ask-text', className: 'wo-ask-text', rows: 3, maxlength: 500, dir: 'auto' });
        var error = el('div', { className: 'wo-ask-error', role: 'alert' });
        var box = el('dialog', { id: 'wo-ask', className: 'wo-ask', 'aria-labelledby': 'wo-ask-title' }, [
            el('div', { className: 'wo-ask-job' }, [el('bdi', {}, [card.order_number]), ' · ', el('bdi', {}, [card.item])]),
            el('label', { id: 'wo-ask-title', className: 'wo-ask-title', 'for': 'wo-ask-text' }, [text('what_problem')]),
            field,
            error,
            el('div', { className: 'wo-ask-buttons' }, [
                el('button', { type: 'button', className: 'wo-big-button', onclick: submit }, [text('send')]),
                el('button', { type: 'button', className: 'wo-undo', onclick: closeAsk }, [text('cancel')])
            ])
        ]);

        function submit() {
            if (sending[card.id]) { return; }  // a second tap or Enter
            error.textContent = '';
            // Without a word it is "Other", as before.
            send('problem', card.id, field.value.trim() || text('other')).then(function (message) {
                error.textContent = message;
                if (!message && box.parentNode) { box.parentNode.removeChild(box); }
            });
        }

        field.addEventListener('keydown', function (ev) {
            // Enter also ends a word in some keyboards (isComposing): that one does not send.
            if (ev.key === 'Enter' && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); submit(); }
        });
        document.body.appendChild(box);
        box.showModal();  // above the page, which cannot be reached until it closes
        field.focus();
    }

    // In the lines it was written in: a size, a colour, the words to print.
    function noteBox(label, words) {
        return el('div', { className: 'wo-note' }, [
            el('b', {}, [label]), ' ', el('span', { className: 'wo-lines', dir: 'auto' }, [words])
        ]);
    }

    // Across the top of the card, in their own colours: the cashier's alert and the urgent order.
    function bands(card) {
        if (!card.alert && !card.urgent) { return null; }
        return el('div', { className: 'wo-bands' }, [
            card.alert ? el('div', { className: 'wo-call-band' }, [text('from_the_cashier') + ' · ' + card.alert]) : null,
            card.urgent ? el('div', { className: 'wo-urgent-band' }, [text('urgent')]) : null
        ]);
    }

    function stepCard(card) {
        var header = [
            el('div', { className: 'wo-headline' }, [
                el('span', { className: 'wo-number' }, [card.order_number]),
                card.is_sample ? el('span', { className: 'wo-badge' }, [text('sample')]) : null,
                // Only when there is an older paper of the same order: the worker compares the two.
                card.ticket_version > 1
                    ? el('span', { className: 'wo-version' }, [text('ticket_version') + ' ' + card.ticket_version]) : null
            ]),
            el('div', { className: 'wo-item' }, [card.item + ' × ' + card.qty]),
            card.customer_note ? noteBox(text('customer_note'), card.customer_note) : null,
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
        if (card.note) { details.push(noteBox(text('note'), card.note)); }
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
            actions.push(el('div', { className: 'wo-problem wo-lines', dir: 'auto' }, [card.problem_reason || text('problem')]));
        }
        return el('article', {
            className: 'wo-card ' + (card.state === 'problem' ? 'wo-card-problem ' : '')
                + (card.alert ? 'wo-card-call ' : '') + (card.urgent ? 'wo-card-urgent ' : '')
                + urgencyClass(card.urgency),
            'data-step': card.id
        }, [
            bands(card),
            el('div', { className: 'wo-job' }, header),
            el('div', { className: 'wo-details' }, details),
            el('div', { className: 'wo-actions' }, actions)
        ]);
    }

    // First what the cashier alerts about, then the urgent orders.
    function rank(card) { return (card.alert ? 0 : 2) + (card.urgent ? 0 : 1); }

    function renderCards(data) {
        var main = document.getElementById('wo-main');
        main.innerHTML = '';
        if (DISPLAY_ONLY) { return; }
        data.own_steps.sort(function (a, b) {
            return rank(a) - rank(b) || (a.pickup || '').localeCompare(b.pickup || '');
        });
        var work = data.own_steps.filter(function (c) { return c.state === 'ready' || c.state === 'problem'; });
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
            var alerted = waiting.filter(function (c) { return c.alert; }).length;
            var urgent = waiting.filter(function (c) { return c.urgent; }).length;
            var coming = menu('coming', 'wo-coming', text('coming_up') + ' (' + waiting.length + ')', [
                alerted ? mark('wo-call-mark', 'alert', alerted) : null,
                urgent ? mark('wo-urgent-mark', 'urgent', urgent) : null
            ]);
            waiting.forEach(function (card) {
                coming.appendChild(el('div', { className: 'wo-waiting' }, [
                    card.alert ? mark('wo-call-mark', 'alert') : null,
                    card.urgent ? mark('wo-urgent-mark', 'urgent') : null,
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
        announceNews(data.stations);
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

    // Tells the server, then draws the cards again. Resolves to what went wrong, or to '' when nothing did.
    function send(action, stepId, reason) {
        sending[stepId] = true;
        var payload = { step_id: stepId };
        if (reason) { payload.reason = reason; }
        return request(action, payload).then(function () { return ''; }, function (err) {
            // A TypeError is fetch failing to reach the server; anything else is the server's own message.
            return err instanceof TypeError ? text('connection_lost') : err.message;
        }).then(function (message) {
            return refresh().then(function () {
                delete sending[stepId];
                return message;
            });
        });
    }

    function doAction(action, stepId, reason) {
        if (isSecondTap(action, stepId)) { return; }
        send(action, stepId, reason).then(function (message) {
            if (message) { showBanner('wo-banner-connection', message); }
        });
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
