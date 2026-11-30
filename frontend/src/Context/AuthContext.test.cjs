const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const {runInNewContext} = require('node:vm');
const {transformSync} = require('esbuild');
const {jsx} = require('react/jsx-runtime');

const source = readFileSync(join(__dirname, 'AuthContext.jsx'), 'utf8');
const {code} = transformSync(source, {loader: 'jsx', format: 'cjs', jsx: 'automatic'});
const email = 'user@example.com';
const sessionUser = {profile: {email}, permissions: [], groups: []};
const jwt = (token_type, extra = {}) => {
    const claims = {exp: Math.floor(Date.now() / 1000) + 3600, token_type, user_id: email, ...extra};
    return `e30.${Buffer.from(JSON.stringify(claims)).toString('base64url')}.signature`;
};

function setup(responses, storage = new Map()) {
    const module = {exports: {}};
    const states = [];
    let hook = 0;
    let initialize;
    let lastRequest;
    let timer;
    runInNewContext(code, {
        module, exports: module.exports,
        console: {log() {}, error() {}},
        setTimeout: (callback, delay) => { timer = {callback, delay}; return 1; },
        clearTimeout: () => { timer = undefined; },
        localStorage: {
            getItem: key => storage.get(key),
            setItem: (key, value) => storage.set(key, value),
            removeItem: key => storage.delete(key),
        },
        require(name) {
            if (name === 'react') {
                return {
                    createContext: () => ({Provider: 'provider'}),
                    useState(initial) {
                        const index = hook++;
                        if (!(index in states)) states[index] = initial;
                        return [states[index], value => { states[index] = value; }];
                    },
                    useRef: current => ({current}),
                    useCallback: fn => fn,
                    useEffect: effect => { initialize = effect; },
                };
            }
            if (name === 'react/jsx-runtime') return {jsx};
            if (name === 'jwt-decode') return require('jwt-decode');
            if (name === '@sentry/react') return {captureException() {}};
            if (name === '../api/api') {
                return {
                    fetchCustom(_method, path, options) {
                        lastRequest = {path, ...options};
                        try {
                            options.onSuccess?.(responses[path]);
                        } catch (error) {
                            options.onError(error);
                        }
                    },
                    defaultErrorHandler: (error, setPopup) => setPopup({message: error.message}),
                };
            }
            throw new Error(`Unexpected import: ${name}`);
        },
    });
    const render = () => {
        hook = 0;
        return module.exports.AuthProvider({}).props.value;
    };
    return {render, storage, initialize: () => initialize(), request: () => lastRequest, timer: () => timer};
}

test('rejects mismatched identity and incomplete permission claims before writing to storage', async () => {
    for (const user of [{...sessionUser, profile: {email: 'other@example.com'}}, {...sessionUser, permissions: null}]) {
        const h = setup({'/login/': {access: jwt('access', {user})}});
        assert.match(await h.render().login(email, 'test'), /non valida/);
        assert.equal(h.storage.size, 0);
    }
});

test('restores valid user claims without the legacy user entry and refreshes using the cookie', () => {
    const access = jwt('access', {user: sessionUser});
    const refreshed = jwt('access', {user: sessionUser, jti: 'new'});
    const refresh = jwt('refresh', {exp: 1});
    const storage = new Map([['accessToken', access], ['refreshToken', refresh], ['user', 'not-json']]);
    const h = setup({'/api/token/refresh/': {access: refreshed}}, storage);
    h.render();
    h.initialize();
    assert.equal(h.render().user.profile.email, email);
    h.render().refreshAccessToken();
    assert.equal(h.request().body, undefined);
    assert.equal(h.render().accessToken, refreshed);
    assert.equal(storage.has('refreshToken'), false);
    assert.equal(storage.has('user'), false);
    h.render().logout();
    assert.equal(h.request().path, '/logout/');
    assert.equal(h.request().body, undefined);
    assert.equal(storage.size, 0);
});

test('keeps the existing access token until it expires when cookie refresh fails', () => {
    const access = jwt('access', {user: sessionUser, exp: Math.floor(Date.now() / 1000) + 10});
    const h = setup({}, new Map([['accessToken', access]]));
    h.render();
    h.initialize();
    h.render().refreshAccessToken();
    assert.equal(h.render().accessToken, access);
    assert.ok(h.timer().delay > 0);
    h.timer().callback();
    assert.equal(h.render().accessToken, null);
    assert.equal(h.request().path, '/api/token/refresh/');
});
