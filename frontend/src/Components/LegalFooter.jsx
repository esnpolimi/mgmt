// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2025-2026 Erasmus Student Network - Politecnico di Milano

import {Box, Link, Typography} from '@mui/material';
import {PROJECT_IDENTITY} from '../utils/projectIdentity';

export default function LegalFooter({compact = false}) {
    return (
        <Box
            component="footer"
            aria-label="Informazioni legali e licenza"
            onClick={(e) => e.stopPropagation()}
            sx={{
                px: compact ? 1.5 : 1,
                py: compact ? 1 : 2,
                textAlign: 'center',
            }}>
            <Typography
                variant="caption"
                component="p"
                color="text.secondary"
                sx={{m: 0, lineHeight: 1.4, fontSize: compact ? '0.7rem' : '0.75rem'}}>
                &copy; {PROJECT_IDENTITY.copyrightYears} {PROJECT_IDENTITY.organizationShortName} &middot;{' '}
                <Link
                    href={PROJECT_IDENTITY.repositoryUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    underline="hover"
                    color="inherit">
                    {PROJECT_IDENTITY.licenseShort}
                </Link>
            </Typography>
        </Box>
    );
}
