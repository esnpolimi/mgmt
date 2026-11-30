const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const {runInNewContext} = require('node:vm');
const {transformSync} = require('esbuild');
const {jsx, jsxs, Fragment} = require('react/jsx-runtime');

function loadComponent(relPath, mocks = {}) {
    const source = readFileSync(join(__dirname, relPath), 'utf8');
    const {code} = transformSync(source, {loader: 'jsx', format: 'cjs', jsx: 'automatic'});
    const module = {exports: {}};
    const defaultMuiProxy = new Proxy({}, {get: (_, key) => key});
    runInNewContext(code, {
        module,
        exports: module.exports,
        require(name) {
            if (name in mocks) return mocks[name];
            if (name === 'react') return mocks.react || {useRef: (v) => ({current: v})};
            if (name === 'react/jsx-runtime') return {jsx, jsxs, Fragment};
            if (name === '@mui/material' || name === '@mui/material/styles') return defaultMuiProxy;
            if (name.startsWith('@mui/icons-material/')) return name.split('/').pop();
            throw new Error(`Unexpected import in ${relPath}: ${name}`);
        },
    });
    return module.exports.default;
}

function findNode(node, predicate) {
    if (!node || typeof node !== 'object') return undefined;
    if (predicate(node)) return node;
    const children = [node.props?.children].flat(Infinity);
    for (const child of children) {
        const found = findNode(child, predicate);
        if (found) return found;
    }
    return undefined;
}

test('StatusBanner renders polite loading status and error/success alerts', () => {
    const StatusBanner = loadComponent('Components/StatusBanner.jsx');
    const loadingTree = StatusBanner({state: 'loading', loadingText: 'Verifying...'});
    const statusBox = findNode(loadingTree, n => n.props?.role === 'status');
    assert.ok(statusBox, 'loading state must expose role="status"');
    assert.equal(statusBox.props['aria-live'], 'polite');

    const errorTree = StatusBanner({state: 'error', message: 'Invalid link'});
    const alert = findNode(errorTree, n => n.type === 'Alert');
    assert.equal(alert.props.severity, 'error');
});

test('ReceiptFileUpload triggers file input on Enter and Space keys', () => {
    let clicked = 0;
    const inputRef = {current: {click: () => { clicked += 1; }}};
    const ReceiptFileUpload = loadComponent('Components/common/ReceiptFileUpload.jsx', {
        react: {default: {}, useRef: () => inputRef},
    });
    const tree = ReceiptFileUpload({file: null, onFileChange: () => {}, label: 'Upload File'});
    const labelButton = findNode(tree, n => n.type === 'Button' && n.props?.component === 'label');
    assert.ok(labelButton, 'upload button must exist');

    let prevented = 0;
    labelButton.props.onKeyDown({key: 'Enter', preventDefault: () => { prevented += 1; }});
    labelButton.props.onKeyDown({key: ' ', preventDefault: () => { prevented += 1; }});
    assert.equal(clicked, 2);
    assert.equal(prevented, 2);
});

test('WhatsAppGroupCard uses WCAG AA green contrast and exposes QR accessible label', () => {
    const WhatsAppGroupCard = loadComponent('Components/events/WhatsAppGroupCard.jsx', {
        '@mui/material': new Proxy({}, {
            get: (_, key) => key === 'useMediaQuery' ? () => true : key,
        }),
        '@mui/material/styles': {useTheme: () => ({breakpoints: {up: () => '(min-width:900px)'}})},
        'qrcode.react': {QRCodeSVG: 'QRCodeSVG'},
    });
    const tree = WhatsAppGroupCard({url: 'https://mgmt.esnpolimi.it/event/1/whatsapp?t=abc'});
    const joinBtn = findNode(tree, n => n.type === 'Button');
    assert.notEqual(joinBtn.props.sx.bgcolor.toLowerCase(), '#25d366', 'must not use low-contrast #25D366 on white text');
    const qrRegion = findNode(tree, n => n.props?.role === 'img' && /QR code/i.test(n.props?.['aria-label'] || ''));
    assert.ok(qrRegion, 'QR code wrapper must expose descriptive aria-label');
});

test('LogoutButton exposes accessible label', () => {
    const LogoutButton = loadComponent('Components/LogoutButton.jsx', {
        '../Context/AuthContext': {useAuth: () => ({logout: () => {}})},
        'react-router-dom': {useNavigate: () => () => {}},
    });
    const tree = LogoutButton();
    assert.equal(tree.props['aria-label'], 'Logout');
});

test('ErasmusForm avoids mismatched document-type labelId and number-type phone inputs', () => {
    const source = readFileSync(join(__dirname, 'Pages/ErasmusForm.jsx'), 'utf8');
    assert.ok(source.includes('id="document-type-label"'), 'document type InputLabel id must match Select labelId');
    assert.ok(!source.includes('id="idType-label"'), 'legacy mismatched idType-label must not remain');
    assert.ok(!/name="phone_number"[\s\S]{0,120}type="number"/.test(source), 'phone_number must not use type="number"');
    assert.ok(source.includes('<FormHelperText error sx={{ml: 4}}>This declaration is required</FormHelperText>'));
});

test('public email validation preserves the accepted format without backtracking', () => {
    const source = readFileSync(join(__dirname, 'utils/isValidEmail.js'), 'utf8');
    const {code} = transformSync(source, {format: 'cjs'});
    const module = {exports: {}};
    runInNewContext(code, {module, exports: module.exports});
    const {isValidEmail} = module.exports;
    assert.equal(isValidEmail('name+tag@example.co.uk'), true);
    assert.equal(isValidEmail('name@example.co.'), true);
    for (const invalid of ['name@.example', 'name@example.', 'name@@example.com', 'name@example.com\n', `name@${'.'.repeat(100_000)} `]) {
        assert.equal(isValidEmail(invalid), false);
    }
});

test('LegalFooter renders accessible footer landmark and external license link', () => {
    const LegalFooter = loadComponent('Components/LegalFooter.jsx', {
        '../utils/projectIdentity': {
            PROJECT_IDENTITY: {
                organizationShortName: 'ESN Polimi',
                licenseShort: 'AGPL-3.0',
                copyrightYears: '2025-2026',
                repositoryUrl: 'https://github.com/esnpolimi/mgmt',
            },
        },
    });
    const tree = LegalFooter({compact: true});
    assert.equal(tree.props.component, 'footer');
    assert.equal(tree.props['aria-label'], 'Informazioni legali e licenza');
    const link = findNode(tree, n => n.type === 'Link');
    assert.equal(link.props.href, 'https://github.com/esnpolimi/mgmt');
    assert.equal(link.props.rel, 'noopener noreferrer');
});
