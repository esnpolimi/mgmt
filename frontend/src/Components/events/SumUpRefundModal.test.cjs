const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const {runInNewContext} = require('node:vm');
const {transformSync} = require('esbuild');
const {jsx, jsxs} = require('react/jsx-runtime');

function setup(initialLock = false) {
    const hooks = [];
    const requests = [];
    const closed = [];
    const storage = new Map(initialLock ? [['sumup-refund-pending:7', '1']] : []);
    let cursor = 0;
    let effects = [];
    const react = {
        useState(initial) {
            const index = cursor++;
            if (!(index in hooks)) hooks[index] = initial;
            return [hooks[index], value => { hooks[index] = typeof value === 'function' ? value(hooks[index]) : value; }];
        },
        useRef(initial) {
            const index = cursor++;
            return hooks[index] ??= {current: initial};
        },
        useEffect(effect) {
            const index = cursor++;
            if (!(index in hooks)) { hooks[index] = true; effects.push(effect); }
        }
    };
    const source = readFileSync(join(__dirname, 'SumUpRefundModal.jsx'), 'utf8');
    const {code} = transformSync(source, {loader: 'jsx', format: 'cjs', jsx: 'automatic'});
    const module = {exports: {}};
    runInNewContext(code, {
        module, exports: module.exports,
        sessionStorage: {
            getItem: key => storage.get(key),
            setItem: (key, value) => storage.set(key, value),
            removeItem: key => storage.delete(key)
        },
        require(name) {
            if (name === 'react') return react;
            if (name === 'react/jsx-runtime') return {jsx, jsxs};
            if (name === '@mui/material') return new Proxy({}, {get: (_, key) => key});
            if (name === '../ConfirmDialog') return {__esModule: true, default: 'ConfirmDialog'};
            if (name === '../../api/api') return {fetchCustom: (...args) => requests.push(args)};
            if (name === '../../utils/sharedStyles') return {styleESNcardModal: {}};
            throw new Error(`Unexpected import: ${name}`);
        }
    });
    const render = () => {
        cursor = 0;
        const tree = module.exports.default({
            open: true, subscription: {id: 7, profile_name: 'Mario'},
            onClose: (...args) => closed.push(args), onBack() {}
        });
        const run = effects;
        effects = [];
        run.forEach(effect => effect());
        return tree;
    };
    const find = (node, predicate) => {
        if (!node || typeof node !== 'object') return undefined;
        if (predicate(node)) return node;
        return [node.props?.children, node.props?.control].flat(Infinity)
            .map(child => find(child, predicate)).find(Boolean);
    };
    const button = (tree, label) => find(tree, node => node.type === 'Button' && node.props.children === label);
    render();
    return {render, find, button, requests, storage, closed};
}

function load(harness, data) {
    harness.requests[0][2].onSuccess(data);
    harness.requests[0][2].onFinally();
}

const items = [
    {key: 'quota', label: 'Quota storica', amount: '10.05', eligible: true, reason: null},
    {key: 'deposit', label: 'Cauzione', amount: '4.20', eligible: false, reason: 'Già rimborsata'}
];

test('uses backend values, confirms selected items and blocks duplicate submissions', () => {
    const h = setup();
    assert.equal(h.requests[0][1], '/sumup/refunds/7/');
    load(h, {items, blocked_reason: null});
    let tree = h.render();
    const checkboxes = [];
    const collect = node => {
        if (!node || typeof node !== 'object') return;
        if (node.type === 'Checkbox') checkboxes.push(node);
        [node.props?.children, node.props?.control].flat(Infinity).forEach(collect);
    };
    collect(tree);
    assert.equal(checkboxes[1].props.disabled, true);
    checkboxes[0].props.onChange({target: {checked: true}});
    tree = h.render();
    h.button(tree, 'Rimborsa con SumUp').props.onClick();
    tree = h.render();
    const dialog = h.find(tree, node => node.type === 'ConfirmDialog');
    assert.match(dialog.props.message, /Quota storica.*€10\.05.*metodo di pagamento originale/);
    dialog.props.onConfirm();
    dialog.props.onConfirm();
    assert.equal(h.requests.length, 2);
    assert.equal(JSON.stringify(h.requests[1][2].body), '{"items":["quota"],"notes":""}');
    assert.equal(h.storage.get('sumup-refund-pending:7'), '1');
    h.render().props.onClose();
    assert.equal(h.closed.length, 0);
    h.requests[1][2].onSuccess({}, {status: 201});
    assert.equal(h.storage.size, 0);
    assert.equal(h.closed[0][0], true);
});

test('blocked, invalid and uncertain results cannot be submitted', async () => {
    const blocked = setup();
    load(blocked, {items, blocked_reason: 'Pagamento non rimborsabile'});
    assert.equal(blocked.button(blocked.render(), 'Rimborsa con SumUp').props.disabled, true);
    const invalid = setup();
    load(invalid, {items: [{...items[0], amount: '1.234'}], blocked_reason: null});
    assert.equal(invalid.button(invalid.render(), 'Rimborsa con SumUp').props.disabled, true);
    const h = setup();
    load(h, {items, blocked_reason: null});
    let tree = h.render();
    h.find(tree, node => node.type === 'Checkbox').props.onChange({target: {checked: true}});
    tree = h.render();
    h.button(tree, 'Rimborsa con SumUp').props.onClick();
    h.find(h.render(), node => node.type === 'ConfirmDialog').props.onConfirm();
    await h.requests[1][2].onError(new Error('Network failed'));
    tree = h.render();
    assert.equal(h.button(tree, 'Rimborsa con SumUp').props.disabled, true);
    assert.equal(h.storage.get('sumup-refund-pending:7'), '1');
    const reopened = setup(true);
    load(reopened, {items, blocked_reason: null});
    assert.ok(reopened.button(reopened.render(), 'Ho verificato: aggiorna lo stato'));
});

test('a definite client error displays the backend message and permits retry', async () => {
    const h = setup();
    load(h, {items, blocked_reason: null});
    h.find(h.render(), node => node.type === 'Checkbox').props.onChange({target: {checked: true}});
    h.button(h.render(), 'Rimborsa con SumUp').props.onClick();
    h.find(h.render(), node => node.type === 'ConfirmDialog').props.onConfirm();
    await h.requests[1][2].onError({status: 400, json: async () => ({error: 'Voce non valida'})});
    const tree = h.render();
    assert.ok(h.find(tree, node => node.type === 'Alert' && node.props.children === 'Voce non valida'));
    assert.equal(h.button(tree, 'Rimborsa con SumUp').props.disabled, false);
    assert.equal(h.storage.size, 0);
});

test('only Board can open the separate SumUp flow from the manual modal', () => {
    const hooks = [];
    let cursor = 0;
    let effect;
    const react = {
        useState(initial) {
            const index = cursor++;
            if (!(index in hooks)) hooks[index] = initial;
            return [hooks[index], value => { hooks[index] = typeof value === 'function' ? value(hooks[index]) : value; }];
        },
        useMemo: fn => fn(),
        useEffect: fn => { effect = fn; }
    };
    const source = readFileSync(join(__dirname, 'ReimburseSelectionModal.jsx'), 'utf8');
    const {code} = transformSync(source, {loader: 'jsx', format: 'cjs', jsx: 'automatic'});
    const module = {exports: {}};
    runInNewContext(code, {
        module, exports: module.exports,
        require(name) {
            if (name === 'react') return react;
            if (name === 'react/jsx-runtime') return {jsx, jsxs};
            if (name === '@mui/material') return new Proxy({}, {get: (_, key) => key});
            if (name === '../../api/api') return {fetchCustom: (_method, _path, options) => {
                options.onSuccess([]);
                options.onFinally();
            }};
            if (name === '../../utils/sharedStyles') return {styleESNcardModal: {}};
            return {__esModule: true, default: name};
        }
    });
    const render = isBoardMember => {
        cursor = 0;
        return module.exports.default({
            open: true, event: {}, subscription: {id: 7}, isBoardMember, onClose() {}
        });
    };
    const find = (node, predicate) => {
        if (!node || typeof node !== 'object') return undefined;
        if (predicate(node)) return node;
        return [node.props?.children, node.props?.control].flat(Infinity)
            .map(child => find(child, predicate)).find(Boolean);
    };
    render(false);
    effect();
    assert.equal(find(render(false), node => node.props?.children === 'Rimborso digitale SumUp'), undefined);
    find(render(true), node => node.props?.children === 'Rimborso digitale SumUp').props.onClick();
    assert.equal(render(true).type, './SumUpRefundModal');
});
