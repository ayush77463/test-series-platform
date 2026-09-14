/**
 * Phoenix V4 — Technical User Environment Telemetry Collector
 * Lightweight, non-blocking technical observer.
 * Gathers standard browser-exposed environment diagnostics strictly scoped to Phoenix.
 * Completely fail-safe: wrapped in try/catch to never affect student experience.
 */
(function() {
    'use strict';

    try {
        // 1. Scoped pseudonymous visitor_id (client-scoped storage)
        var STORAGE_KEY = 'phoenix_vid';
        var STORAGE_CREATED_KEY = 'phoenix_vid_created';
        var visitorId = '';
        var vidCreatedTs = null;
        try {
            visitorId = localStorage.getItem(STORAGE_KEY);
            var storedCreated = localStorage.getItem(STORAGE_CREATED_KEY);
            if (!visitorId || visitorId.length < 10) {
                visitorId = 'pvid_' + Math.random().toString(36).substring(2, 11) + Date.now().toString(36);
                vidCreatedTs = Date.now();
                localStorage.setItem(STORAGE_KEY, visitorId);
                localStorage.setItem(STORAGE_CREATED_KEY, vidCreatedTs.toString());
            } else {
                vidCreatedTs = storedCreated ? parseInt(storedCreated, 10) : null;
            }
        } catch (e) {
            visitorId = 'pvid_incog_' + Math.random().toString(36).substring(2, 11);
            vidCreatedTs = Date.now();
        }

        // 2. Client Platform Signals Normalization Data
        var platformSignals = {
            platform: navigator.platform || null,
            userAgentData_platform: (navigator.userAgentData && navigator.userAgentData.platform) ? navigator.userAgentData.platform : null,
            mobile: (navigator.userAgentData && navigator.userAgentData.mobile !== undefined) ? navigator.userAgentData.mobile : (('ontouchstart' in window) && window.innerWidth < 768),
            brands: (navigator.userAgentData && navigator.userAgentData.brands) ? navigator.userAgentData.brands : null
        };

        // 3. Hardware / Display Diagnostics
        var screenInfo = {
            width: window.screen ? window.screen.width : null,
            height: window.screen ? window.screen.height : null,
            avail_w: window.screen ? window.screen.availWidth : null,
            avail_h: window.screen ? window.screen.availHeight : null,
            color_depth: window.screen ? window.screen.colorDepth : null,
            viewport_w: window.innerWidth || null,
            viewport_h: window.innerHeight || null,
            dpr: window.devicePixelRatio || 1,
            touch: ('ontouchstart' in window) || (navigator.maxTouchPoints > 0),
            max_touch_points: navigator.maxTouchPoints || 0,
            orientation: (window.screen && window.screen.orientation) ? window.screen.orientation.type : null,
            device_class: (('ontouchstart' in window) && window.innerWidth < 768) ? 'Mobile' : ((window.innerWidth < 1024 && ('ontouchstart' in window)) ? 'Tablet' : 'Desktop')
        };

        // 4. Technical Browser Capabilities & First-Party Storage
        var capabilities = {
            cookies_enabled: navigator.cookieEnabled || false,
            local_storage: false,
            session_storage: false,
            webgl: false,
            webgl_renderer: null,
            webrtc: (typeof RTCPeerConnection !== 'undefined'),
            service_worker: ('serviceWorker' in navigator),
            webassembly: (typeof WebAssembly === 'object'),
            notifications: ('Notification' in window) ? Notification.permission : 'unsupported',
            logical_cores: navigator.hardwareConcurrency || null,
            device_memory: navigator.deviceMemory || null,
            online: navigator.onLine !== undefined ? navigator.onLine : true
        };

        try {
            localStorage.setItem('__p_test', '1');
            localStorage.removeItem('__p_test');
            capabilities.local_storage = true;
        } catch (e) {}

        try {
            sessionStorage.setItem('__p_test', '1');
            sessionStorage.removeItem('__p_test');
            capabilities.session_storage = true;
        } catch (e) {}

        try {
            var canvas = document.createElement('canvas');
            var gl = canvas.getContext('webgl') || canvas.getContext('experimental-webgl');
            if (gl) {
                capabilities.webgl = true;
                var debugInfo = gl.getExtension('WEBGL_debug_renderer_info');
                if (debugInfo) {
                    capabilities.webgl_renderer = gl.getParameter(debugInfo.UNMASKED_RENDERER_WEBGL) || null;
                }
            }
        } catch (e) {}

        // 5. Connection / Network Environment
        function getConnectionInfo() {
            var conn = navigator.connection || navigator.mozConnection || navigator.webkitConnection;
            if (!conn) return null;
            return {
                effective_type: conn.effectiveType || null,
                downlink: conn.downlink !== undefined ? conn.downlink : null,
                rtt: conn.rtt !== undefined ? conn.rtt : null,
                save_data: conn.saveData !== undefined ? conn.saveData : null,
                online: navigator.onLine !== undefined ? navigator.onLine : true
            };
        }

        // 6. Locale & Environment
        var localeInfo = {
            timezone: (Intl && Intl.DateTimeFormat) ? Intl.DateTimeFormat().resolvedOptions().timeZone : null,
            utc_offset: -new Date().getTimezoneOffset() / 60,
            language: navigator.language || navigator.userLanguage || null,
            languages: navigator.languages ? Array.prototype.slice.call(navigator.languages, 0, 5) : [navigator.language]
        };

        // 7. Non-intrusive Browser Geolocation check (strictly explicit permission)
        var browserLocation = { status: 'NOT REQUESTED' };
        if (navigator.permissions && navigator.permissions.query) {
            try {
                navigator.permissions.query({ name: 'geolocation' }).then(function(perm) {
                    if (perm.state === 'granted' && navigator.geolocation) {
                        browserLocation.status = 'GRANTED';
                        navigator.geolocation.getCurrentPosition(function(pos) {
                            browserLocation = {
                                status: 'AVAILABLE',
                                latitude: pos.coords.latitude,
                                longitude: pos.coords.longitude,
                                accuracy: Math.round(pos.coords.accuracy),
                                timestamp: pos.timestamp || Date.now()
                            };
                        }, function() {
                            browserLocation = { status: 'UNAVAILABLE' };
                        }, { timeout: 3000, maximumAge: 600000 });
                    } else if (perm.state === 'denied') {
                        browserLocation = { status: 'DENIED' };
                    } else if (perm.state === 'prompt') {
                        browserLocation = { status: 'PROMPT' };
                    } else {
                        browserLocation = { status: 'NOT REQUESTED' };
                    }
                }).catch(function() {});
            } catch (e) {}
        }

        // 8. Telemetry Dispatcher
        function emitTelemetry(eventType, metadata) {
            try {
                var meta = metadata || {};
                
                // Attach baseline environment payload
                meta.screen = screenInfo;
                meta.platform_signals = platformSignals;
                meta.capabilities = capabilities;
                meta.connection = getConnectionInfo();
                meta.locale = localeInfo;
                meta.first_party_storage = {
                    cookies_enabled: capabilities.cookies_enabled,
                    local_storage: capabilities.local_storage,
                    session_storage: capabilities.session_storage,
                    visitor_id_created: vidCreatedTs
                };

                if (browserLocation.status === 'AVAILABLE') {
                    meta.browser_location = browserLocation;
                } else {
                    meta.browser_location_status = browserLocation.status;
                }

                var payload = {
                    event_type: eventType,
                    page: window.location.pathname || '/',
                    visitor_id: visitorId,
                    client_timestamp: new Date().toISOString(),
                    metadata: meta
                };

                var jsonString = JSON.stringify(payload);
                var endpoint = '/api/telemetry/event';

                if (navigator.sendBeacon) {
                    var blob = new Blob([jsonString], { type: 'application/json' });
                    navigator.sendBeacon(endpoint, blob);
                } else if (window.fetch) {
                    fetch(endpoint, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: jsonString,
                        keepalive: true
                    }).catch(function() {});
                }
            } catch (err) {
                // Completely fail-safe: Never interrupt student workflows
            }
        }

        // 8. Initial Page View
        if (document.readyState === 'complete' || document.readyState === 'interactive') {
            emitTelemetry('page_view', { title: document.title });
        } else {
            window.addEventListener('DOMContentLoaded', function() {
                emitTelemetry('page_view', { title: document.title });
            });
        }

        // 9. Periodic Heartbeat for Live Presence (every 25 seconds, paused when hidden)
        setInterval(function() {
            if (!document.hidden) {
                emitTelemetry('heartbeat', { page: window.location.pathname });
            }
        }, 25000);

        document.addEventListener('visibilitychange', function() {
            if (!document.hidden) {
                emitTelemetry('heartbeat', { page: window.location.pathname, visibility: 'restored' });
            }
        });

        // 10. Throttled UI interaction telemetry (buttons, navigation, palette)
        var lastClickTime = 0;
        document.addEventListener('click', function(e) {
            try {
                var now = Date.now();
                if (now - lastClickTime < 400) return;

                var target = e.target;
                var interactiveEl = target.closest('button, a, input[type="submit"], input[type="button"], .interactive-element, .q-palette-btn, .nav-tab, .filter-chip');
                if (!interactiveEl) return;

                lastClickTime = now;
                var elText = (interactiveEl.innerText || interactiveEl.value || interactiveEl.getAttribute('aria-label') || '').trim();
                if (elText.length > 50) elText = elText.substring(0, 47) + '...';

                var clickMeta = {
                    tag: interactiveEl.tagName.toLowerCase(),
                    id: interactiveEl.id || null,
                    text: elText || null
                };

                var eventName = 'ui_click';
                if (interactiveEl.classList.contains('q-palette-btn') || interactiveEl.dataset.qindex !== undefined) {
                    eventName = 'question_navigate';
                    clickMeta.q_index = interactiveEl.dataset.qindex || null;
                } else if (interactiveEl.id === 'submitTestBtn' || (elText && elText.toLowerCase().indexOf('submit') !== -1)) {
                    eventName = 'submit_click';
                }

                emitTelemetry(eventName, clickMeta);
            } catch (err) {}
        }, true);

        // Safe client logging handle
        window.phoenixTelemetry = {
            record: function(eventType, metadata) {
                emitTelemetry(eventType, metadata);
            }
        };

    } catch (globalErr) {}
})();
