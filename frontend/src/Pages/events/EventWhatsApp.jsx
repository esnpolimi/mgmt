import {useEffect, useState} from 'react';
import {useLocation} from 'react-router-dom';
import {Alert, Box, Button, CircularProgress, Container, Typography} from '@mui/material';
import WhatsAppIcon from '@mui/icons-material/WhatsApp';
import {fetchCustom} from '../../api/api';

const WHATSAPP_CHAT_PREFIX = 'https://chat.whatsapp.com/';
const INVITE_PATH_RE = /^https:\/\/chat\.whatsapp\.com\/((?:[A-Za-z0-9_-]+\/)*[A-Za-z0-9_-]+)\/?(?:[?#].*)?$/;

// Rebuilds the redirect from a constant origin so only a whitelisted invite path reaches window.location.
function sanitizeWhatsAppInviteUrl(rawUrl) {
    if (typeof rawUrl !== 'string') return null;
    const match = INVITE_PATH_RE.exec(rawUrl.trim());
    return match ? `${WHATSAPP_CHAT_PREFIX}${match[1]}` : null;
}

/**
 * Stable entry point sent by email / encoded in QR codes.
 * Resolves the event's *current* WhatsApp group link (organizers may replace it) and redirects to it.
 */
export default function EventWhatsApp() {
    const location = useLocation();
    const search = new URLSearchParams(location.search);
    const subscriptionId = search.get('subscriptionId');
    const token = search.get('t');
    const [status, setStatus] = useState('loading'); // loading | ready | unavailable
    const [link, setLink] = useState(null);

    useEffect(() => {
        if (!subscriptionId || !token) {
            setStatus('unavailable');
            return;
        }
        void fetchCustom('GET', `/subscription/${subscriptionId}/whatsapp/?t=${encodeURIComponent(token)}`, {
            auth: false,
            onSuccess: (data) => {
                const safeHref = sanitizeWhatsAppInviteUrl(data?.whatsapp_group_link);
                if (!safeHref) {
                    setStatus('unavailable');
                    return;
                }
                setLink(safeHref);
                setStatus('ready');
                window.location.replace(safeHref);
            },
            onError: () => setStatus('unavailable'),
        });
    }, [subscriptionId, token]);

    return (
        <Container component="main" maxWidth="sm">
            <Box sx={{mt: 6, display: 'flex', flexDirection: 'column', alignItems: 'center', textAlign: 'center', gap: 2}}>
                <WhatsAppIcon aria-hidden="true" sx={{fontSize: 48, color: '#0e7a3d'}}/>
                <Typography variant="h4" component="h1" className="sr-only">
                    Event WhatsApp Group
                </Typography>
                {status === 'loading' && (
                    <Box role="status" aria-live="polite" sx={{display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 1}}>
                        <CircularProgress aria-label="Loading WhatsApp group link"/>
                        <Typography variant="body2" color="text.secondary">Checking WhatsApp group link...</Typography>
                    </Box>
                )}
                {status === 'ready' && (
                    <Box role="status" aria-live="polite" sx={{display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 2}}>
                        <Typography>Opening WhatsApp...</Typography>
                        <Button variant="contained" href={link} sx={{bgcolor: '#0e7a3d', color: '#ffffff', '&:hover': {bgcolor: '#0a5e2e'}}}>
                            Open the group
                        </Button>
                    </Box>
                )}
                {status === 'unavailable' && (
                    <Alert severity="info" sx={{width: '100%'}}>
                        The WhatsApp group link is not available for this subscription.
                        If you think this is a mistake, please contact the event organizers.
                    </Alert>
                )}
            </Box>
        </Container>
    );
}
