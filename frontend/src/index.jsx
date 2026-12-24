// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2025-2026 Erasmus Student Network - Politecnico di Milano

import * as Sentry from "@sentry/react";
const isLocalHost = ["localhost", "127.0.0.1"].includes(location.hostname);

if (!isLocalHost) {
    window.API_HOST = "https://mgmt.esnpolimi.it/backend";
    Sentry.init({
        dsn: "https://f7ee9b97bae2c35e767d8e156eb7b116@o4509581352828928.ingest.de.sentry.io/4509581461487696",
        sendDefaultPii: false,
        environment: 'production',
        beforeSend(event) {
            // Instagram/Google in-app browsers inject a native bridge script that throws on its own: not our code.
            const frames = event.exception?.values?.flatMap(v => v.stacktrace?.frames || []) || [];
            const isBridgeNoise = frames.some(f => /^(dispatchToBridge|sendPostMessage|sendDataToNative|logLoginFormFocused)$/.test(f.function || '')
                || (f.filename || '').includes('iabjs://'));
            return isBridgeNoise ? null : event;
        },
    });
}
else window.API_HOST = `${location.protocol}//${location.hostname}:8000/backend`;
// console.log("API_HOST set to " + window.API_HOST);


import ReactDOM from 'react-dom/client';
import './index.css';
import App from './App';
import reportWebVitals from './reportWebVitals';
import {createTheme, responsiveFontSizes, ThemeProvider} from '@mui/material/styles';
import CssBaseline from '@mui/material/CssBaseline';
import {itIT} from '@mui/material/locale';

const theme = createTheme({
    typography: {
        fontFamily: 'Roboto, Arial, sans-serif',
        h1: {fontFamily: 'Lato, Arial, sans-serif'},
        h2: {fontFamily: 'Lato, Arial, sans-serif'},
        h3: {fontFamily: 'Lato, Arial, sans-serif'},
        h4: {fontFamily: 'Lato, Arial, sans-serif'},
        h5: {fontFamily: 'Lato, Arial, sans-serif'},
    },
    palette: {
        primary: {main: '#1976d2'},
        secondary: {main: '#dc004e'},
        cyan: {main: '#00aeef', contrastText: '#ffffff'},
        magenta: {main: '#ec008c', contrastText: '#ffffff'},
        gray: {main: '#999999', contrastText: '#ffffff'},
    },
});

const localizedTheme = responsiveFontSizes(createTheme(theme, itIT));

const root = ReactDOM.createRoot(document.getElementById('root'));

root.render(
    <Sentry.ErrorBoundary fallback={<p>An unexpected error occurred.</p>}>
        <ThemeProvider theme={localizedTheme}>
            <CssBaseline/>
            <App/>
        </ThemeProvider>
    </Sentry.ErrorBoundary>
);

reportWebVitals();
