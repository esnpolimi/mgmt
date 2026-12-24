// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2025-2026 Erasmus Student Network - Politecnico di Milano
import {defineConfig} from 'vite';
import react from '@vitejs/plugin-react';

console.log(">>> VITE CONFIG LOADED <<<");

const PROJECT_BANNER =
    '/*! ESN Polimi Management System | Copyright (C) 2025-2026 Erasmus Student Network - Politecnico di Milano | AGPL-3.0-or-later | https://github.com/esnpolimi/mgmt | Fingerprint: 05ae73c8-a6be-51f0-95fe-3836a186e101 */';

function projectIdentityBannerPlugin() {
    return {
        name: 'esn-polimi-identity-banner',
        generateBundle(_, bundle) {
            for (const asset of Object.values(bundle)) {
                if (asset.type === 'chunk' && asset.fileName.endsWith('.js')) {
                    asset.code = `${PROJECT_BANNER}\n${asset.code}`;
                } else if (asset.type === 'asset' && asset.fileName.endsWith('.css') && typeof asset.source === 'string') {
                    asset.source = `${PROJECT_BANNER}\n${asset.source}`;
                }
            }
        },
    };
}

export default defineConfig({
    base: '/',
    plugins: [react(), projectIdentityBannerPlugin()],
    server: {
        port: 3000, // You can use the same port as CRA
        open: false, // Opens the browser automatically. Set to false (avoid errors when containerized in docker)
        host: true, // needed for docker
        watch: {usePolling: true}, // needed for hot reload when using docker
        minify: false, // to avoid issues with production builds
    },
    build: {
        outDir: "build",
        chunkSizeWarningLimit: 2000,
    },
});