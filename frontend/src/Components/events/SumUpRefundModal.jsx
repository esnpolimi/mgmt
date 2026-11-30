import React, {useEffect, useRef, useState} from 'react';
import {Alert, Box, Button, Checkbox, CircularProgress, FormControlLabel, Modal, TextField, Typography} from '@mui/material';
import ConfirmDialog from '../ConfirmDialog';
import {fetchCustom} from '../../api/api';
import {styleESNcardModal as style} from '../../utils/sharedStyles';

const keys = new Set(['quota', 'deposit', 'services']);
const formatCents = cents => `${Math.floor(cents / 100)}.${String(cents % 100).padStart(2, '0')}`;

function parseItems(data) {
    if (!Array.isArray(data?.items) || !(data.blocked_reason === null || typeof data.blocked_reason === 'string')) {
        throw new Error('Risposta SumUp non valida.');
    }
    const seen = new Set();
    return data.items.map(item => {
        const amount = String(item.amount);
        if (!keys.has(item.key) || seen.has(item.key) || typeof item.label !== 'string' ||
            typeof item.eligible !== 'boolean' ||
            !/^\d+(\.\d{1,2})?$/.test(amount)) {
            throw new Error('Risposta SumUp non valida.');
        }
        const [euros, decimals = ''] = amount.split('.');
        const cents = Number(BigInt(euros) * 100n + BigInt((decimals + '00').slice(0, 2)));
        if (!Number.isSafeInteger(cents)) throw new Error('Risposta SumUp non valida.');
        seen.add(item.key);
        return {...item, cents};
    });
}

export default function SumUpRefundModal({open, subscription, onClose, onBack}) {
    const [items, setItems] = useState([]);
    const [selected, setSelected] = useState([]);
    const [notes, setNotes] = useState('');
    const [blocked, setBlocked] = useState(null);
    const [error, setError] = useState('');
    const [loading, setLoading] = useState(true);
    const [submitting, setSubmitting] = useState(false);
    const [confirming, setConfirming] = useState(false);
    const [uncertain, setUncertain] = useState(false);
    const [reload, setReload] = useState(0);
    const pending = useRef(false);
    const storageKey = `sumup-refund-pending:${subscription?.id}`;
    const path = `/sumup/refunds/${subscription?.id}/`;

    useEffect(() => {
        let active = true;
        setLoading(true);
        setError('');
        setSelected([]);
        setItems([]);
        setBlocked(null);
        try {
            setUncertain(sessionStorage.getItem(storageKey) === '1');
        } catch (_error) {
            setUncertain(true);
            setError('Impossibile verificare lo stato locale del rimborso.');
        }
        if (!subscription?.id) {
            setError('Iscrizione non trovata.');
            setLoading(false);
            return () => { active = false; };
        }
        void fetchCustom('GET', path, {
            onSuccess: data => {
                if (!active) return;
                try {
                    setItems(parseItems(data));
                    setBlocked(data.blocked_reason || null);
                } catch (err) {
                    setError(err.message);
                }
            },
            onError: async response => {
                let message = 'Impossibile caricare le voci SumUp.';
                try {
                    const data = await response.json();
                    if (data.error) message = data.error;
                } catch (_error) { /* Network errors may not have a JSON response. */ }
                if (active) setError(message);
            },
            onFinally: () => { if (active) setLoading(false); }
        });
        return () => { active = false; };
    }, [path, reload, storageKey, subscription?.id]);

    const selectedItems = items.filter(item => selected.includes(item.key) && item.eligible);
    const total = selectedItems.reduce((sum, item) => sum + item.cents, 0);
    const validTotal = Number.isSafeInteger(total);

    const submit = () => {
        if (pending.current || uncertain || blocked || !selectedItems.length || !validTotal) return;
        pending.current = true;
        setConfirming(false);
        setError('');
        try {
            sessionStorage.setItem(storageKey, '1');
        } catch (_error) {
            pending.current = false;
            setError('Impossibile salvare lo stato del rimborso: operazione non inviata.');
            return;
        }
        setSubmitting(true);
        void fetchCustom('POST', path, {
            body: {items: selectedItems.map(item => item.key), notes},
            onSuccess: (data, response) => {
                const status = (response || data)?.status;
                if (status === 200 || status === 201) {
                    try { sessionStorage.removeItem(storageKey); } catch (_error) { /* Keep the conservative lock. */ }
                    onClose(true, 'Rimborso digitale SumUp completato');
                } else {
                    setUncertain(true);
                    setError('Risposta inattesa dal server.');
                }
                pending.current = false;
                setSubmitting(false);
            },
            onError: async (response, originalResponse) => {
                const status = response?.status || originalResponse?.status;
                let message = 'Errore durante il rimborso SumUp.';
                try {
                    const data = await response.json();
                    if (data.error) message = data.error;
                } catch (_error) { /* Network errors may not have a JSON response. */ }
                if (status >= 400 && status < 500 && status !== 408 && status !== 429) {
                    try {
                        sessionStorage.removeItem(storageKey);
                    } catch (_error) {
                        setUncertain(true);
                    }
                } else {
                    setUncertain(true);
                }
                setError(message);
                pending.current = false;
                setSubmitting(false);
            }
        });
    };

    const acknowledgeVerification = () => {
        try {
            sessionStorage.removeItem(storageKey);
            setUncertain(false);
            setReload(value => value + 1);
        } catch (error) {
            console.error('Unable to clear the local SumUp refund lock', error);
            setUncertain(true);
            setError('Impossibile aggiornare lo stato locale del rimborso.');
        }
    };

    const close = () => { if (!pending.current) onClose(false); };
    return (
        <Modal open={open} onClose={close}>
            <Box sx={style}>
                <Typography variant="h4" component="h2" gutterBottom>Rimborso digitale SumUp</Typography>
                <Typography gutterBottom>
                    L&apos;importo sarà rimborsato sul metodo di pagamento utilizzato da {subscription?.profile_name}.
                </Typography>
                {loading && <CircularProgress aria-label="Caricamento voci SumUp"/>}
                {error && <Alert severity="error">{error}</Alert>}
                {blocked && <Alert severity="warning">{blocked}</Alert>}
                {uncertain && (
                    <Alert severity="warning">
                        Esito incerto: il rimborso potrebbe essere stato eseguito. Verifica su SumUp e nel gestionale prima di riprovare.
                        <Button disabled={submitting} onClick={acknowledgeVerification}>
                            Ho verificato: aggiorna lo stato
                        </Button>
                    </Alert>
                )}
                {!loading && items.map(item => (
                    <Box key={item.key}>
                        <FormControlLabel
                            control={<Checkbox checked={selected.includes(item.key)}
                                               disabled={!item.eligible || Boolean(blocked) || submitting || uncertain}
                                               onChange={event => setSelected(current => event.target.checked
                                                   ? [...current, item.key] : current.filter(key => key !== item.key))}/>}
                            label={`${item.label} (€${formatCents(item.cents)})`}
                        />
                        {!item.eligible && item.reason && <Typography variant="body2">{item.reason}</Typography>}
                    </Box>
                ))}
                {!loading && !items.length && !error && <Typography>Nessuna voce disponibile.</Typography>}
                <Typography>Totale selezionato: <b>€{validTotal ? formatCents(total) : 'non valido'}</b></Typography>
                <TextField fullWidth label="Note (opzionale)" value={notes} disabled={submitting || uncertain}
                           slotProps={{htmlInput: {maxLength: 800}}}
                           onChange={event => setNotes(event.target.value)} sx={{my: 2}}/>
                <Box sx={{display: 'flex', gap: 1}}>
                    <Button disabled={submitting} onClick={onBack}>Indietro</Button>
                    <Button disabled={submitting} onClick={close}>Chiudi</Button>
                    <Button variant="contained" disabled={loading || submitting || uncertain || Boolean(blocked) || !selectedItems.length || !validTotal}
                            onClick={() => setConfirming(true)}>Rimborsa con SumUp</Button>
                </Box>
                <ConfirmDialog open={confirming}
                               message={`Confermi il rimborso di ${selectedItems.map(item => item.label).join(', ')} per €${formatCents(total)} sul metodo di pagamento originale?`}
                               onConfirm={submit} onClose={() => setConfirming(false)}/>
            </Box>
        </Modal>
    );
}
