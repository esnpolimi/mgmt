const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const {runInNewContext} = require('node:vm');
const {transformSync} = require('esbuild');
const {jsx, jsxs} = require('react/jsx-runtime');

test('a failed event request shows an error instead of crashing', () => {
    const hooks = [];
    let cursor = 0;
    let effect;
    let request;
    const react = {
        useState(initial) {
            const index = cursor++;
            if (!(index in hooks)) hooks[index] = initial;
            return [hooks[index], value => { hooks[index] = value; }];
        },
        useEffect: fn => { effect = fn; }
    };
    const source = readFileSync(join(__dirname, 'Event.jsx'), 'utf8');
    const {code} = transformSync(source, {loader: 'jsx', format: 'cjs', jsx: 'automatic'});
    const module = {exports: {}};
    runInNewContext(code, {
        module, exports: module.exports,
        require(name) {
            if (name === 'react') return react;
            if (name === 'react/jsx-runtime') return {jsx, jsxs};
            if (name === 'react-router-dom') return {
                useLocation: () => ({}), useNavigate: () => () => {}, useParams: () => ({id: '101'})
            };
            if (name === '../../Context/AuthContext') return {useAuth: () => ({user: {permissions: [], groups: []}})};
            if (name === '../../api/api') return {
                fetchCustom: (_method, _path, options) => { request = options; },
                defaultErrorHandler: (error, setPopup) => setPopup({message: error.message, state: 'error'})
            };
            if (name === '@mui/material') return new Proxy({}, {get: (_, key) => key});
            return {__esModule: true, default: name};
        }
    });
    const render = () => { cursor = 0; return module.exports.default(); };
    render();
    effect();
    request.onError(new Error('Errore di caricamento'));
    request.onFinally();
    const tree = render();
    const find = node => {
        if (!node || typeof node !== 'object') return false;
        if (node.type === '../../Components/Popup' && node.props.message === 'Errore di caricamento') return true;
        return [node.props?.children].flat(Infinity).some(find);
    };
    assert.ok(find(tree));
});
