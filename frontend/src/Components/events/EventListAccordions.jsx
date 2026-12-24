import React, {useState, useMemo, memo} from 'react';
import {
    Box,
    Button,
    Chip,
    IconButton,
    LinearProgress,
    Typography,
    Collapse,
    FormControlLabel,
    Switch,
    TextField,
    MenuItem,
    Tooltip
} from '@mui/material';
import {
    PersonAdd as PersonAddIcon,
    Ballot as BallotIcon,
    PriceCheck as PriceCheckIcon,
    OpenInNew as OpenInNewIcon,
    ExpandMore as ExpandMoreIcon,
    ExpandLess as ExpandLessIcon,
    EditNote as EditNoteIcon,
    ContentCopy as ContentCopyIcon,
    Check as CheckIcon,
    ArrowUpward as ArrowUpwardIcon,
    ArrowDownward as ArrowDownwardIcon,
    ForwardToInbox as ForwardToInboxIcon
} from '@mui/icons-material';
import {MaterialReactTable, useMaterialReactTable} from 'material-react-table';
import {MRT_Localization_IT} from "material-react-table/locales/it";
import dayjs from "dayjs";
import {profileDisplayNames} from '../../utils/displayAttributes';

function renderDynamicFieldValue(fieldType, value) {
    if (fieldType === 'l') {
        if (!value) return '';
        return (
            <span data-copy-value={value}>
                <Button
                    variant="text"
                    color="primary"
                    sx={{textTransform: 'none', padding: 0, minWidth: 0}}
                    endIcon={<OpenInNewIcon fontSize="small"/>}
                    onClick={() => window.open(value, '_blank', 'noopener,noreferrer')}
                >
                    Link Drive
                </Button>
            </span>
        );
    }
    if (fieldType === 'm' && Array.isArray(value)) return value.join(', ');
    if (fieldType === 'b') {
        if (typeof value !== 'boolean') return '';
        return value ? 'Si' : 'No';
    }
    return value ?? '';
}

function toExcelSafe(value) {
    if (typeof value !== 'string') return value;
    const s = value.trim();
    return /^[=+\-@]/.test(s) ? `'${s}` : value;
}

function isSubscriptionUnpaid(sub) {
    if (!sub || sub.sumup_transaction_id) return false;
    const quotaPending = sub.status_quota === 'pending';
    const depositPending = sub.status_cauzione === 'pending';
    const servicesPending = Number(sub.services_total || 0) > 0 && sub.status_services === 'pending';
    return quotaPending || depositPending || servicesPending;
}

function getSubscriptionRecipientEmail(sub) {
    return sub?.profile?.email || sub?.additional_data?.form_email || sub?.additional_data?.external_email || '';
}

function extractCopyableHeaderValues(headerRow) {
    if (!headerRow) return [];
    const ths = Array.from(headerRow.querySelectorAll('th'));
    return ths
        .filter(th => {
            if (th.querySelector('button[title="Copia nomi colonne (Excel)"]')) return false;
            if (th.querySelector('input[type="checkbox"]')) return false;
            if ('profileHeader' in th.dataset) return false;
            const txt = th.innerText.trim();
            if (txt === 'Profilo') return false;
            return txt !== 'Azioni';
        })
        .map(th => th.innerText.replace(/\s+/g, ' ').trim())
        .map(txt => txt.replace(/\b\d+\b/g, ' ').replace(/\s+/g, ' ').trim())
        .filter(Boolean);
}

function extractCopyableRowValues(rowElement) {
    if (!rowElement) return [];
    const tds = Array.from(rowElement.querySelectorAll('td'));
    return tds
        .filter(td => {
            if (td.querySelector('button[title="Copia riga (Excel)"]')) return false;
            if (td.querySelector('input[type="checkbox"]')) return false;
            if ('profileCell' in td.dataset) return false;
            if (td.querySelector('button[title="Modifica Risposte Form"]')) return false;
            return true;
        })
        .map(td => {
            const copyValueElement = td.querySelector('[data-copy-value]');
            if (copyValueElement) return copyValueElement.dataset.copyValue;
            return td.innerText.replaceAll(/\s+/g, ' ').trim();
        })
        .map(toExcelSafe);
}

function extractFallbackRowValues(row) {
    const visibleCells = row.getVisibleCells()
        .filter(c => !['copy', 'profile_name', 'actions', 'mrt-row-select'].includes(c.column.id));
    return visibleCells.map(cell => {
        if (cell.column.id === 'subscribed_at' || cell.column.id === 'paid_at') {
            const dt = row.original?.[cell.column.id];
            const s = dt ? dayjs(dt).format('DD/MM/YYYY HH:mm') : '';
            return toExcelSafe(s);
        }
        let raw = cell.getValue();
        if (raw === null || raw === undefined) return '';
        if (Array.isArray(raw)) raw = raw.join(', ');
        if (typeof raw === 'object') raw = '';
        const s = String(raw).replace(/\s+/g, ' ').trim();
        return toExcelSafe(s);
    });
}

const DEFAULT_SORT = {criterion: 'subscribed_at', direction: 'desc'};
const LISTA_UNICA_ID = 'lista-unica'; // virtual list id (never sent to the backend)

const SORT_CRITERIA = [
    {value: 'subscribed_at', label: 'Data iscrizione (form)'},
    {value: 'paid_at', label: 'Data pagamento', requiresPayment: true},
    {value: 'name_surname', label: 'Nome Cognome'},
    {value: 'surname_name', label: 'Cognome Nome'},
];

function getSortNames(sub) {
    if (sub?.profile) return {name: sub.profile.name || '', surname: sub.profile.surname || ''};
    if (sub?.external_first_name || sub?.external_last_name) {
        return {name: sub.external_first_name || '', surname: sub.external_last_name || ''};
    }
    // Manually added externals may only have external_name (often the email)
    const fallback = sub?.external_name || '';
    return {name: fallback, surname: fallback};
}

function getSortValue(sub, criterion) {
    switch (criterion) {
        case 'subscribed_at':
        case 'paid_at': {
            const dt = sub?.[criterion];
            return dt ? dayjs(dt).valueOf() : null;
        }
        case 'name_surname': {
            const {name, surname} = getSortNames(sub);
            return `${name} ${surname}`.trim() || null;
        }
        case 'surname_name': {
            const {name, surname} = getSortNames(sub);
            return `${surname} ${name}`.trim() || null;
        }
        default:
            return null;
    }
}

function sortSubscriptions(subs, sort) {
    const {criterion, direction} = sort || DEFAULT_SORT;
    const sign = direction === 'asc' ? 1 : -1;
    const keyed = subs.map(sub => ({sub, key: getSortValue(sub, criterion)}));
    keyed.sort((a, b) => {
        // Missing values (e.g. unpaid under payment date) always go last
        if (a.key === null && b.key === null) return a.sub.id - b.sub.id;
        if (a.key === null) return 1;
        if (b.key === null) return -1;
        const cmp = typeof a.key === 'string'
            ? a.key.localeCompare(b.key, 'it', {sensitivity: 'base'})
            : a.key - b.key;
        return cmp !== 0 ? sign * cmp : sign * (a.sub.id - b.sub.id);
    });
    return keyed.map(k => k.sub);
}

const CopyHeadersButton = memo(function CopyHeadersButton() {
    const [copiedHead, setCopiedHead] = React.useState(false);

    const handleCopyHeaders = async (e) => {
        e.stopPropagation();
        try {
            const thead = e.currentTarget.closest('thead');
            if (!thead) return;
            const headerRow = thead.querySelector('tr');
            const values = extractCopyableHeaderValues(headerRow);
            if (!values.length) return;
            await navigator.clipboard.writeText(values.join('\t'));
            setCopiedHead(true);
            setTimeout(() => setCopiedHead(false), 1500);
        } catch (err) {
            console.error('Header copy failed', err);
        }
    };

    return (
        <Box sx={{display: 'flex', alignItems: 'center'}}>
            <IconButton size="small" onClick={handleCopyHeaders} aria-label="Copia nomi colonne (Excel)" title="Copia nomi colonne (Excel)">
                {copiedHead ? <CheckIcon fontSize="inherit" color="success"/> : <ContentCopyIcon fontSize="inherit"/>}
            </IconButton>
            {copiedHead && (
                <Typography variant="caption" color="success.main" sx={{ml: 0.5}}>
                    Copiato
                </Typography>
            )}
        </Box>
    );
});

const CopyRowButton = memo(function CopyRowButton({row}) {
    const [copied, setCopied] = React.useState(false);

    const handleCopy = async (e) => {
        e.stopPropagation();
        try {
            const rowEl = e.currentTarget.closest('tr');
            let values = extractCopyableRowValues(rowEl);
            if (!values.length) values = extractFallbackRowValues(row);
            await navigator.clipboard.writeText(values.join('\t'));
            setCopied(true);
            setTimeout(() => setCopied(false), 1500);
        } catch (err) {
            console.error('Row copy failed', err);
        }
    };

    return (
        <Box sx={{display: 'flex', alignItems: 'center'}}>
            <IconButton size="small" onClick={handleCopy} aria-label="Copia riga (Excel)" title="Copia riga (Excel)">
                {copied ? <CheckIcon fontSize="inherit" color="success"/> : <ContentCopyIcon fontSize="inherit"/>}
            </IconButton>
            {copied && (
                <Typography variant="caption" color="success.main" sx={{ml: 0.5}}>
                    Copiato
                </Typography>
            )}
        </Box>
    );
});

export default memo(function EventListAccordions({
                                                     data,
                                                     onOpenSubscriptionModal,
                                                     onEditSubscription,
                                                     onMoveToList,
                                                     onOpenReimburseDeposits,
                                                     onOpenReimburseMenu,
                                                     onOpenPrintableLibetatorie,
                                                     onOpenEditAnswers,
                                                     onSendPaymentLinks,
                                                     sendingPaymentLink,
                                                     canChangeSubscription,
                                                     canChangeTransactions,
                                                     isBoardMember,
                                                     isOrganizer,
                                                     isLeadOrganizer,
                                                 }) {
    const [expandedAccordion, setExpandedAccordion] = useState([]);
    const [copiedSelection, setCopiedSelection] = useState(false);
    // Per-list ordering: listId -> {criterion, direction}
    const [sortByList, setSortByList] = useState({});
    const hasDeposit = data?.deposit > 0;
    const hasQuota = data?.cost > 0;
    const hasPayments = hasQuota || hasDeposit || (Array.isArray(data?.services) && data.services.length > 0);
    const sortCriteria = SORT_CRITERIA.filter(c => !c.requiresPayment || hasPayments);

    const updateListSort = (listId, changes) => {
        setSortByList(prev => ({...prev, [listId]: {...DEFAULT_SORT, ...prev[listId], ...changes}}));
    };

    const toggleCollapse = (panel) => {
        setExpandedAccordion(prev =>
            prev.includes(panel) ? prev.filter(p => p !== panel) : [...prev, panel]
        );
    };

    const handleSubscriptionStatus = () => {
        if (!data) return {chip: <Chip label="Loading..." variant="outlined" size="medium"/>, isActive: false};

        const now = dayjs();
        const startDateTime = data.subscription_start_date ? dayjs(data.subscription_start_date) : null;
        const endDateTime = data.subscription_end_date ? dayjs(data.subscription_end_date) : null;

        let isActive = false;

        if (startDateTime && endDateTime) {
            if (now.isAfter(startDateTime) && now.isBefore(endDateTime)) {
                isActive = true;
            }
        }

        return {isActive};
    };

    // Toggles for showing/hiding columns
    const [showFormColumns, setShowFormColumns] = useState(true);
    const [showAdditionalColumns, setShowAdditionalColumns] = useState(true);
    const [showProfileColumns, setShowProfileColumns] = useState(true);

    // Canonical order for profile fields (same as frontend event form)
    const canonicalProfileOrder = [
        "name", "surname", "birthdate", "email", "latest_esncard", "country", "domicile",
        "phone_prefix", "phone_number", "whatsapp_prefix", "whatsapp_number",
        "latest_document", "course", "matricola_expiration", "person_code", "matricola_number"
    ];

    function orderProfileFields(fields) {
        return canonicalProfileOrder.filter(f => fields.includes(f));
    }

    const listConfigs = useMemo(() => {
        if (!data?.lists) return [];

        const baseProfileFields = Array.isArray(data.profile_fields) ? data.profile_fields : [];
        const getProfileFieldValue = (sub, field) => {
            // If internal profile, use live profile value
            if (sub?.profile && sub.profile[field] !== undefined && sub.profile[field] !== null) {
                return sub.profile[field];
            }
            
            // External user (no profile) -> use external fields
            if (!sub?.profile) {
                switch (field) {
                    case 'name':
                        return sub?.external_first_name || '';
                    case 'surname':
                        return sub?.external_last_name || '';
                    case 'email':
                        return sub?.additional_data?.form_email || sub?.external_email || '';
                    case 'latest_esncard':
                        return sub?.external_has_esncard ? sub?.external_esncard_number || '' : '';
                    case 'whatsapp_number':
                        return sub?.external_whatsapp_number || '';
                    default:
                        return '';
                }
            }
            
            return '';
        };

        // Lista Unica (coordination events): virtual read-only list with every subscriber of the section Main Lists
        const sectionMainListIds = new Set((data.lists || []).filter(l => l.is_main_list && l.section).map(l => l.id));
        const sourceLists = data.lista_unica ? [{
            id: LISTA_UNICA_ID,
            name: 'Lista Unica',
            capacity: data.lista_unica.capacity,
            subscription_count: data.lista_unica.subscription_count,
            is_lista_unica: true,
        }, ...data.lists] : data.lists;

        return sourceLists.map(list => {
            const listSubscriptions = (list.is_lista_unica
                ? data.subscriptions?.filter(sub => sectionMainListIds.has(sub.list_id))
                : data.subscriptions?.filter(sub => sub.list_id === list.id)) || [];
            const eventServices = Array.isArray(data?.services) ? data.services : [];

            const profileFieldSet = new Set(baseProfileFields);
            listSubscriptions.forEach(sub => {
                (sub?.event_profile_fields || []).forEach(field => {
                    if (field) profileFieldSet.add(field);
                });
            });
            const orderedFromCanonical = orderProfileFields(Array.from(profileFieldSet));
            const extras = Array.from(profileFieldSet).filter(f => !orderedFromCanonical.includes(f));
            const mergedProfileFields = [...orderedFromCanonical, ...extras];

            const baseFields = Array.isArray(data.fields) ? data.fields : [];
            const fieldMap = new Map();
            baseFields.forEach(field => {
                if (!field || !field.name) return;
                const key = `${field.field_type || 'form'}::${field.name}`;
                if (!fieldMap.has(key)) fieldMap.set(key, field);
            });
            const technicalAdditionalFields = new Set([
                'subscription_confirmation_email_sent',
                'payment_confirmation_email_sent',
                'online_payment_link_email_sent',
                'subscription_confirmation_email_sent_at',
                'payment_confirmation_email_sent_at',
                'form_email'
            ]);

            listSubscriptions.forEach(sub => {
                (sub?.event_fields || []).forEach(field => {
                    if (!field || !field.name) return;
                    const key = `${field.field_type || 'form'}::${field.name}`;
                    if (!fieldMap.has(key)) fieldMap.set(key, field);
                });
                const ensureField = (fieldType, name, value) => {
                    if (!name) return;
                    const safeType = fieldType || 'form';
                    if (safeType === 'additional' && technicalAdditionalFields.has(name)) {
                        return;
                    }
                    const key = `${safeType}::${name}`;
                    if (fieldMap.has(key)) return;
                    let inferredType = 't';
                    if (Array.isArray(value)) {
                        inferredType = 'm';
                    } else if (typeof value === 'boolean') {
                        inferredType = 'b';
                        if (safeType === 'additional' && /_confirmation/i.test(name)) {
                            return;
                        }
                    }
                    fieldMap.set(key, {
                        name,
                        type: inferredType,
                        field_type: safeType,
                    });
                };
                Object.entries(sub?.form_data || {}).forEach(([name, value]) => ensureField('form', name, value));
                Object.entries(sub?.additional_data || {}).forEach(([name, value]) => ensureField('additional', name, value));
            });
            const mergedFields = Array.from(fieldMap.values());

            // --- Dynamic columns ---
            let dynamicColumns = [];

            // Profile fields (now blue headers, display-only, toggleable)
            if (showProfileColumns) {
                dynamicColumns = dynamicColumns.concat(
                    mergedProfileFields.map(field => ({
                        accessorKey: `profile_field_${field}`,
                        header: profileDisplayNames[field] || (field.charAt(0).toUpperCase() + field.slice(1)),
                        size: 50,
                        Cell: ({row}) => getProfileFieldValue(row.original, field),
                        muiTableHeadCellProps: {
                            sx: {color: 'primary.main'}
                        }
                    }))
                );
            }

            // Split fields into form and additional
            const formFields = mergedFields.filter(f => (f.field_type || 'form') === 'form');
            const additionalFields = mergedFields.filter(f => f.field_type === 'additional');

            // Form fields (still orange)
            let formFieldColumns = showFormColumns ? formFields.map((field, idx) => ({
                accessorKey: `form_field_${idx}`,
                header: field.name,
                size: 50,
                Cell: ({row}) => {
                    const sub = row.original;
                    const val = sub.form_data?.[field.name];
                    return renderDynamicFieldValue(field.type, val);
                },
                muiTableHeadCellProps: {sx: {color: '#b25000'}}
            })) : [];

            // Form notes (orange)
            const formNotesColumn = showFormColumns ? {
                accessorKey: 'form_notes',
                header: 'Note Form',
                size: 50,
                Cell: ({row}) => row.original.form_notes || '',
                muiTableHeadCellProps: {sx: {color: '#b25000'}}
            } : null;

            // Additional fields (keep magenta / purple)
            let additionalFieldColumns = showAdditionalColumns ? additionalFields.map((field, idx) => ({
                accessorKey: `additional_field_${idx}`,
                header: field.name === 'payment_failed' ? (
                    <Tooltip title="Indica che l'ultimo tentativo di pagamento online è fallito.">
                        <span>Pagamento fallito</span>
                    </Tooltip>
                ) : field.name,
                size: 50,
                Cell: ({row}) => {
                    const sub = row.original;
                    const val = sub.additional_data?.[field.name];
                    return renderDynamicFieldValue(field.type, val);
                },
                muiTableHeadCellProps: {sx: {color: 'mediumvioletred'}}
            })) : [];

            // Coordination events: section chosen by the subscriber (useful in Waiting/Form/custom lists)
            const sectionColumns = data.is_coordination ? [{
                accessorKey: 'section_label',
                header: 'Sezione',
                size: 50,
                Cell: ({row}) => row.original.section_label || '',
            }] : [];

            // Order: section, profile fields, form fields, form notes, additional fields
            dynamicColumns = [
                ...sectionColumns,
                ...dynamicColumns,
                ...formFieldColumns,
                ...(formNotesColumn ? [formNotesColumn] : []),
                ...additionalFieldColumns
            ];

            const serviceStatusColumns = eventServices.map((svc, idx) => {
                const rawKey = (svc?.id || svc?.name || idx);
                const safeKey = String(rawKey).replace(/\W+/g, '_');
                return {
                    accessorKey: `service_status_${safeKey}`,
                    header: `Stato servizio ${svc?.name || `Servizio ${idx + 1}`}`,
                    size: 60,
                    Cell: ({row}) => {
                        const sub = row.original;
                        const selected = (sub?.selected_services || []).find(s => {
                            const key = s?.service_id || s?.id || s?.name;
                            return key === (svc?.id || svc?.name) || (s?.name && svc?.name && s.name === svc.name);
                        });
                        if (!selected) return '';
                        const status = sub?.status_services;
                        let label, color;
                        if (status === 'pending') {
                            label = 'In attesa';
                            color = 'error';
                        } else if (status === 'paid') {
                            label = 'Pagato';
                            color = 'success';
                        } else if (status === 'reimbursed') {
                            label = 'Rimborsato';
                            color = 'warning';
                        } else {
                            label = status || '';
                            color = 'default';
                        }
                        return <Chip label={label} color={color}/>;
                    }
                };
            });

            const listSubscriptionsColumns = [
                {
                    accessorKey: 'id',
                    header: 'ID',
                    size: 50,
                },
                {
                    accessorKey: 'subscribed_at',
                    header: 'Iscritto il',
                    size: 50,
                    Cell: ({row}) => {
                        const dt = row.original?.subscribed_at;
                        return dt ? dayjs(dt).format('DD/MM/YYYY HH:mm') : '';
                    }
                },
                {
                    accessorKey: 'profile_name',
                    header: 'Profilo',
                    size: 50,
                    muiTableHeadCellProps: {'data-profile-header': 1},
                    muiTableBodyCellProps: {'data-profile-cell': 1},
                    Cell: ({row}) => {
                        const sub = row.original;
                        if (sub.external_name) {
                            return <span>{sub.external_name}</span>;
                        }
                        return (
                            <span>
                                <Button variant="text"
                                        color="primary"
                                        sx={{textTransform: 'none', padding: 0, minWidth: 0}}
                                        endIcon={<OpenInNewIcon fontSize="small"/>}
                                        onClick={() => window.open(`/profile/${sub.profile_id}`, '_blank', 'noopener,noreferrer')}>
                                    Apri
                                </Button>
                            </span>
                        );
                    }
                },
                hasQuota && {
                    accessorKey: 'status_quota',
                    header: 'Stato Quota',
                    size: 50,
                    Cell: ({cell}) => {
                        const status = cell.getValue();
                        let color, label;
                        if (status === 'pending') {
                            color = 'error';
                            label = 'In attesa';
                        } else if (status === 'paid') {
                            color = 'success';
                            label = 'Pagata (' + (cell.row.original.account_name || '-') + ')';
                        } else if (status === 'reimbursed') {
                            color = 'warning';
                            label = 'Rimborsata';
                        } else {
                            color = 'default';
                            label = status;
                        }
                        return <Chip label={label} color={color}/>;
                    }
                },
                hasPayments && {
                    accessorKey: 'paid_at',
                    header: 'Pagato il',
                    size: 50,
                    Cell: ({row}) => {
                        const dt = row.original?.paid_at;
                        return dt ? dayjs(dt).format('DD/MM/YYYY HH:mm') : '';
                    }
                },
                hasDeposit && {
                    accessorKey: 'status_cauzione',
                    header: 'Stato Cauzione',
                    size: 50,
                    Cell: ({cell}) => {
                        const status = cell.getValue();
                        let label, color;
                        if (status === 'pending') {
                            label = 'In attesa';
                            color = 'error';
                        } else if (status === 'paid') {
                            label = 'Pagata (' + (cell.row.original.account_name || '-') + ')';
                            color = 'success';
                        } else if (status === 'reimbursed') {
                            label = 'Rimborsata';
                            color = 'warning';
                        } else {
                            label = status;
                            color = 'default';
                        }
                        return <Chip label={label} color={color}/>;
                    }
                },
                ...serviceStatusColumns,
                data.is_allow_external && {
                    accessorKey: 'is_external',
                    header: 'Esterno',
                    size: 50,
                    Cell: ({row}) => {
                        const sub = row.original;
                        const isExternal = !!sub.external_name;
                        return (
                            <Chip
                                label={isExternal ? "Sì" : "No"}
                                color={isExternal ? "success" : "error"}
                                variant="outlined"
                            />
                        );
                    }
                },
                {
                    accessorKey: 'notes',
                    header: 'Note',
                    size: 50,
                },
            ].filter(Boolean);

            // ...existing columns assembly logic...
            let columns;
            const profileIdx = listSubscriptionsColumns.findIndex(col => col.accessorKey === 'profile_name');
            if (profileIdx !== -1) {
                columns = [
                    ...listSubscriptionsColumns.slice(0, profileIdx + 1),
                    ...dynamicColumns,
                    ...listSubscriptionsColumns.slice(profileIdx + 1)
                ];
            } else {
                columns = [...listSubscriptionsColumns, ...dynamicColumns];
            }

            // Actions column (sticky/pinned left)
            const hasServices = Array.isArray(data?.services) && data.services.length > 0;
            const hasAnyRefundCategory = hasDeposit || hasQuota || hasServices;
            const showPaymentLinkAction = Boolean(data?.allow_online_payment && hasPayments && onSendPaymentLinks);
            const actionsColumn = (hasAnyRefundCategory || isBoardMember) ? {
                accessorKey: 'actions',
                header: 'Azioni',
                size: showPaymentLinkAction ? 145 : 120,
                enableSorting: false,
                enableColumnActions: false,
                Cell: ({row}) => {
                    const sub = row.original;
                    const canReimburseQuota = hasQuota && sub.status_quota === 'paid';
                    const canReimburseServices = sub.selected_services?.length > 0 && sub.status_services === 'paid';
                    const canReimburseDeposit = hasDeposit && sub.status_cauzione === 'paid';
                    const canReimburseAny = canReimburseQuota || canReimburseServices || canReimburseDeposit;

                    // --- Disable reimbursement if event.reimbursements_by_organizers_only is true and user is not allowed ---
                    const reimbursementsRestricted = data.reimbursements_by_organizers_only && !(isBoardMember || isOrganizer);

                    const isUnpaid = isSubscriptionUnpaid(sub);
                    const recipientEmail = getSubscriptionRecipientEmail(sub);
                    const paymentLinkTooltip = !canChangeSubscription
                        ? 'Non hai i permessi per inviare il link di pagamento'
                        : !isUnpaid
                            ? 'Iscrizione già pagata'
                            : !recipientEmail
                                ? 'Nessun indirizzo email disponibile'
                                : sub.sumup_checkout_id
                                    ? 'Reinvia link di pagamento (o rigenera se scaduto)'
                                    : 'Invia link di pagamento';

                    return (<>
                        <IconButton
                            title="Modifica Risposte Form"
                            color="primary"
                            disabled={!data.enable_form}
                            onClick={e => {
                                e.stopPropagation();
                                onOpenEditAnswers(sub);
                            }}
                        >
                            <EditNoteIcon/>
                        </IconButton>
                        <IconButton
                            title={reimbursementsRestricted ? 'Rimborso riservato a organizzatori/Board' : 'Rimborsa'}
                            color="secondary"
                            disabled={(!canReimburseAny && !isBoardMember) || reimbursementsRestricted}
                            onClick={e => {
                                e.stopPropagation();
                                if (!reimbursementsRestricted && (canReimburseAny || isBoardMember)) onOpenReimburseMenu(sub);
                            }}
                            style={reimbursementsRestricted ? {opacity: 0.5, pointerEvents: 'none'} : {}}
                        >
                            <PriceCheckIcon/>
                        </IconButton>
                        {showPaymentLinkAction && (
                            <IconButton
                                title={paymentLinkTooltip}
                                aria-label="Invia link di pagamento"
                                color="info"
                                disabled={!canChangeSubscription || !isUnpaid || !recipientEmail || sendingPaymentLink}
                                onClick={e => {
                                    e.stopPropagation();
                                    if (canChangeSubscription && isUnpaid && recipientEmail) {
                                        onSendPaymentLinks([sub]);
                                    }
                                }}
                            >
                                <ForwardToInboxIcon/>
                            </IconButton>
                        )}
                    </>);
                },
            } : {
                accessorKey: 'actions',
                header: 'Azioni',
                size: 120,
                enableSorting: false,
                enableColumnActions: false,
                Cell: ({row}) => {
                    const sub = row.original;
                    return (
                        <IconButton
                            title="Modifica Risposte Form"
                            color="primary"
                            onClick={e => {
                                e.stopPropagation();
                                onOpenEditAnswers(sub);
                            }}
                        >
                            <EditNoteIcon/>
                        </IconButton>
                    );
                }
            };

            // Copy column (sticky/pinned left) with header + row copy (Excel-safe '+')
            const copyColumn = {
                id: 'copy',
                header: '',
                size: 40,
                enableSorting: false,
                enableColumnActions: false,
                Header: () => <CopyHeadersButton/>,
                Cell: ({row}) => <CopyRowButton row={row}/>,
                muiTableHeadCellProps: {sx: {position: 'sticky', left: 0, backgroundColor: 'background.paper', zIndex: 3}},
                muiTableBodyCellProps: {sx: {position: 'sticky', left: 0, backgroundColor: 'background.paper', zIndex: 2}},
            };
            // Keep Copy first, and move Azioni to the last column
            columns.unshift(copyColumn);
            if (!list.is_lista_unica) columns = [...columns, actionsColumn]; // Lista Unica is read-only

            const listSort = {...DEFAULT_SORT, ...sortByList[list.id]};
            const isAscending = listSort.direction === 'asc';

            // Add a caption and toggles for form/aspect columns
            const formAspectCaption = (
                <Box sx={{mb: 1, display: 'flex', alignItems: 'center', gap: {xs: 1, sm: 2}, flexWrap: 'wrap'}}>
                    <Box sx={{display: 'flex', alignItems: 'center', gap: 0.5, width: {xs: '100%', sm: 'auto'}}}>
                        <TextField
                            select
                            size="small"
                            label="Ordina per"
                            value={listSort.criterion}
                            onChange={e => updateListSort(list.id, {criterion: e.target.value})}
                            sx={{minWidth: {xs: 0, sm: 200}, flex: 1}}
                        >
                            {sortCriteria.map(c => (
                                <MenuItem key={c.value} value={c.value}>{c.label}</MenuItem>
                            ))}
                        </TextField>
                        <IconButton
                            size="small"
                            title={isAscending ? 'Crescente' : 'Decrescente'}
                            onClick={() => updateListSort(list.id, {direction: isAscending ? 'desc' : 'asc'})}
                        >
                            {isAscending ? <ArrowUpwardIcon fontSize="small"/> : <ArrowDownwardIcon fontSize="small"/>}
                        </IconButton>
                    </Box>
                    <Box>
                        <FormControlLabel
                            control={
                                <Switch
                                    checked={showProfileColumns}
                                    onChange={(_, checked) => setShowProfileColumns(checked)}
                                    color="primary"
                                />
                            }
                            label="Colonne Profilo"
                            sx={{ml: 1}}
                        />
                    </Box>
                    <Box>
                        <FormControlLabel
                            control={
                                <Switch
                                    checked={showFormColumns}
                                    onChange={(_, checked) => setShowFormColumns(checked)}
                                    color="warning"
                                />
                            }
                            label="Colonne Form"
                            sx={{ml: 1}}
                        />
                    </Box>
                    <Box>
                        <FormControlLabel
                            control={
                                <Switch
                                    checked={showAdditionalColumns}
                                    onChange={(_, checked) => setShowAdditionalColumns(checked)}
                                    color="secondary"
                                />
                            }
                            label="Colonne Aggiuntive"
                            sx={{ml: 1}}
                        />
                    </Box>
                </Box>
            );

            return {
                listId: list.id,
                isListaUnica: !!list.is_lista_unica,
                listName: list.name,
                capacity: list.capacity,
                subscription_count: list.subscription_count,
                subscriptions: sortSubscriptions(listSubscriptions, listSort),
                columns,
                formAspectCaption
            };
        });
    }, [data, hasDeposit, hasQuota, hasPayments, canChangeSubscription, isBoardMember, isOrganizer, onOpenEditAnswers, onOpenReimburseMenu, onOpenReimburseDeposits, onSendPaymentLinks, sendingPaymentLink, showFormColumns, showAdditionalColumns, showProfileColumns, sortByList]);

    // Build a vCard 3.0 file for an array of subscription objects
    const buildVCard = (subs) => {
        const safe = v => (v || '').toString().replace(/[\r\n]+/g, ' ').trim();
        const linesArr = subs.map(sub => {
            let name = '';
            let surname = '';
            if (sub.profile) {
                name = safe(sub.profile.name);
                surname = safe(sub.profile.surname);
            } else if (sub.external_name) {
                const parts = sub.external_name.trim().split(/\s+/);
                name = safe(parts[0]);
                surname = safe(parts.slice(1).join(' '));
            }
            const email = safe(
                (sub.profile && sub.profile.email) ||
                sub.additional_data?.form_email ||
                ''
            );

            const pickNumber = () => {
                const wpPrefix = sub.profile?.whatsapp_prefix;
                const wpNumber = sub.profile?.whatsapp_number;
                const phPrefix = sub.profile?.phone_prefix;
                const phNumber = sub.profile?.phone_number;
                let prefix = '';
                let num = '';
                if (wpPrefix && wpNumber) {
                    prefix = wpPrefix;
                    num = wpNumber;
                } else if (phPrefix && phNumber) {
                    prefix = phPrefix;
                    num = phNumber;
                }
                if (!num) return '';
                let full = prefix && !num.replace(/\s+/g, '').startsWith(prefix.replace(/\s+/g, ''))
                    ? `${prefix}${num}`
                    : num;
                full = full.replace(/\s+/g, '');
                if (full && !full.startsWith('+') && /^\d+$/.test(full)) {
                    full = '+' + full;
                }
                return full;
            };
            const phone = pickNumber();

            const fullName = (name + ' ' + surname).trim();
            const vcardLines = [
                'BEGIN:VCARD',
                'VERSION:3.0',
                `N:${surname};${name};;;`,
                `FN:${fullName}`,
            ];
            if (email) vcardLines.push(`EMAIL;TYPE=INTERNET:${email}`);
            if (phone) vcardLines.push(`TEL;TYPE=CELL,VOICE,WHATSAPP:${phone}`);
            vcardLines.push('END:VCARD');
            return vcardLines.join('\r\n');
        });
        return linesArr.join('\r\n');
    };

    const downloadVCard = (subs) => {
        if (!subs.length) return;
        const content = buildVCard(subs);
        const blob = new Blob([content], {type: 'text/vcard;charset=utf-8'});
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = 'event_contacts.vcf';
        document.body.appendChild(a);
        a.click();
        setTimeout(() => {
            URL.revokeObjectURL(a.href);
            document.body.removeChild(a);
        }, 0);
    };

    const copySelectedRows = async (rows) => {
        try {
            const values = rows.map(row => {
                const rowElement = document.querySelector(`tr[data-index="${row.index}"]`);
                const renderedValues = extractCopyableRowValues(rowElement);
                return renderedValues.length ? renderedValues : extractFallbackRowValues(row);
            });
            await navigator.clipboard.writeText(values.map(row => row.join('\t')).join('\n'));
            setCopiedSelection(true);
            setTimeout(() => setCopiedSelection(false), 1500);
        } catch (err) {
            console.error('Selected rows copy failed', err);
        }
    };

    const lists = useMemo(() => {
        return listConfigs.map(config => ({
            ...config,
            tableOptions: {
                columns: config.columns,
                data: config.subscriptions,
                enableStickyHeader: true,
                enableColumnPinning: true,
                enablePagination: true,
                enableRowSelection: true,
                enableSorting: false,  // server-side sorting only
                enableRowActions: false,
                enableGrouping: false,
                enableSearchHighlighting: true,
                enableFacetedValues: true,
                enableColumnFilters: false,
                enableColumnOrdering: false,
                enableColumnActions: false,
                display: false,
                initialState: {
                    showColumnFilters: false,
                    pagination: {pageSize: 5, pageIndex: 0},
                    columnVisibility: {id: false},
                    columnPinning: {left: ['copy']},
                },
                paginationDisplayMode: 'pages',
                localization: MRT_Localization_IT,
                muiTableBodyRowProps: ({row}) => {
                    const profile = row.original.profile;
                    const matricolaExpiration = profile?.matricola_expiration;
                    const isExpired = matricolaExpiration && dayjs(matricolaExpiration).isBefore(dayjs(), 'day');

                    const tooltipTitle = isExpired
                        ? `⚠️ Matricola scaduta il ${dayjs(matricolaExpiration).format('DD/MM/YYYY')}`
                        : '';

                    return {
                        sx: {
                            backgroundColor: isExpired ? '#ffebee' : 'inherit',
                            '&:hover': {
                                backgroundColor: isExpired ? '#ffcdd2' : 'rgba(0, 0, 0, 0.04)',
                            },
                        },
                        title: tooltipTitle,
                    };
                },
                renderEmptyRowsFallback: () => (
                    <Box sx={{textAlign: 'center', p: 2}}>
                        <Typography variant="body1">Nessuna iscrizione presente</Typography>
                    </Box>
                ),
                muiTablePaginationProps: {
                    labelRowsPerPage: 'Righe per pagina:'
                },
                renderTopToolbarCustomActions: ({table}) => {
                    const selectedRows = table.getSelectedRowModel().rows;
                    const selectedCount = selectedRows.length;
                    const listId = config.listId;
                    const capacity = config.capacity;
                    const subscription_count = config.subscription_count;
                    const {isActive} = handleSubscriptionStatus();
                    const isListaUnica = config.isListaUnica;
                    const listaUnicaFull = !!data.lista_unica?.is_full;
                    return (
                        <Box sx={{display: 'flex', gap: 1, p: {xs: 1, sm: 2}, alignItems: 'center', width: '100%'}}>
                            <Box sx={{display: 'flex', gap: 1, flexGrow: 1, flexWrap: 'wrap'}}>
                                {selectedCount === 0 && (<>
                                        <Button
                                            variant="contained"
                                            color="primary"
                                            startIcon={<PersonAddIcon/>}
                                            disabled={!((capacity === 0 || subscription_count < capacity) && isActive)}
                                            onClick={(e) => {
                                                e.stopPropagation();
                                                onOpenSubscriptionModal(listId);
                                            }}>
                                            ISCRIVI
                                        </Button>
                                    </>
                                )}
                                {selectedCount >= 1 && !isListaUnica && (<>
                                        <Button
                                            variant="outlined"
                                            color="primary"
                                            onClick={() => onMoveToList(selectedRows, listId)}
                                            disabled={!canChangeSubscription}
                                        >
                                            Sposta in Altra Lista
                                        </Button>
                                    </>
                                )}
                                {selectedCount === 1 && !isListaUnica && (
                                    <Button
                                        variant="contained"
                                        color="primary"
                                        onClick={() => onEditSubscription(selectedRows[0].original.id)}
                                        disabled={!canChangeSubscription}
                                    >
                                        Modifica Iscrizione
                                    </Button>
                                )}
                                {selectedCount >= 1 && (
                                    <Button
                                        variant="outlined"
                                        color="primary"
                                        startIcon={copiedSelection ? <CheckIcon/> : <ContentCopyIcon/>}
                                        onClick={() => copySelectedRows(selectedRows)}
                                    >
                                        {copiedSelection ? 'Copiato' : 'Copia selezionate'}
                                    </Button>
                                )}
                                {selectedCount >= 1 && (
                                    <Button
                                        variant="outlined"
                                        color="success"
                                        onClick={() => downloadVCard(selectedRows.map(r => r.original))}
                                    >
                                        Esporta contatti (vCard)
                                    </Button>
                                )}
                                {selectedCount >= 1 && data?.allow_online_payment && hasPayments && onSendPaymentLinks && (() => {
                                    const unpaidWithEmail = selectedRows
                                        .map(r => r.original)
                                        .filter(s => isSubscriptionUnpaid(s) && getSubscriptionRecipientEmail(s));
                                    return (
                                        <Button
                                            variant="outlined"
                                            color="info"
                                            startIcon={<ForwardToInboxIcon/>}
                                            disabled={!canChangeSubscription || unpaidWithEmail.length === 0 || sendingPaymentLink}
                                            onClick={() => onSendPaymentLinks(selectedRows.map(r => r.original))}
                                        >
                                            Invia Link Pagamento
                                        </Button>
                                    );
                                })()}
                                {hasDeposit && canChangeTransactions && selectedCount === 0 && isBoardMember && (
                                    <Button variant="contained"
                                            color="success"
                                            onClick={e => {
                                                e.stopPropagation();
                                                onOpenReimburseDeposits(null, config.listId);
                                            }}
                                    >
                                        Rimborsa Cauzioni
                                    </Button>
                                )}
                                {hasQuota && selectedCount === 0 && (isBoardMember || isLeadOrganizer) && !isListaUnica && (
                                    <Button variant="contained"
                                            color="info"
                                            onClick={e => {
                                                e.stopPropagation();
                                                onOpenPrintableLibetatorie(config.listId);
                                            }}
                                    >
                                        Stampa Liberatorie
                                    </Button>
                                )}
                            </Box>
                        </Box>
                    );
                },
            }
        }));
    }, [listConfigs, data, hasPayments, canChangeSubscription, canChangeTransactions, isBoardMember, isLeadOrganizer, onOpenSubscriptionModal, onEditSubscription, onMoveToList, onOpenReimburseDeposits, onOpenPrintableLibetatorie, onSendPaymentLinks, sendingPaymentLink]);

    if (!lists || lists.length === 0) {
        return <Typography>Nessuna lista disponibile (aggiungine una per poter iscrivere)</Typography>;
    }

    return lists.map(listConfig => {
        const {listId, listName, capacity, subscription_count, tableOptions, formAspectCaption} = listConfig;
        // Add ML/WL label
        const listObj = data.lists?.find(l => l.id === listId);
        let listLabel = null;
        if (listConfig.isListaUnica) {
            listLabel = <Chip label="Sola lettura" color="secondary" size="small" sx={{ml: 1}}/>;
        } else if (listObj?.is_main_list) {
            const mainLabel = listObj.section_label ? `Main List · ${listObj.section_label}` : "Main List";
            listLabel = <Chip label={mainLabel} color="primary" size="small" sx={{ml: 1}}/>;
        } else if (listObj?.is_waiting_list) {
            listLabel = <Chip label="Waiting List" color="warning" size="small" sx={{ml: 1}}/>;
        }
        const isInfinite = capacity === 0;
        const occupancyPercentage = !isInfinite && capacity > 0 ? Math.round((subscription_count / capacity) * 100) : 0;
        const occupancyColor = occupancyPercentage >= 90 ? 'error' : occupancyPercentage >= 60 ? 'warning' : 'success';
        const fixedTableOptions = {...tableOptions, paginationDisplayMode: 'pages'};
        const list = useMaterialReactTable(fixedTableOptions);

        return (
            <Box key={listId} sx={{mt: 2, border: '1px solid #ccc', borderRadius: 2, overflow: 'hidden'}}>
                <Box onClick={() => toggleCollapse(listId)}
                     sx={{display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 1, cursor: 'pointer', padding: {xs: 1, sm: 1.5}, backgroundColor: '#f5f5f5'}}>
                    <BallotIcon sx={{color: 'primary.main', mr: {xs: 0.5, sm: 1}}}/>
                    <Typography variant="h6" component="div" sx={{flexGrow: 1, minWidth: 0, display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 0.5}}>
                        {listName}
                        {listLabel}
                    </Typography>
                    <Box sx={{width: {xs: '100%', sm: '200px'}, order: {xs: 3, sm: 0}, mr: {xs: 0, sm: 2}}}>
                        {isInfinite ? (
                            <Box sx={{display: 'flex', justifyContent: {xs: 'flex-start', sm: 'flex-end'}}}>
                                <Typography variant="body2">{subscription_count} /♾️</Typography>
                            </Box>
                        ) : (
                            <>
                                <Box sx={{display: 'flex', justifyContent: 'space-between'}}>
                                    <Typography variant="body2">{subscription_count} / {capacity}</Typography>
                                </Box>
                                <LinearProgress
                                    variant="determinate"
                                    value={occupancyPercentage}
                                    color={occupancyColor}
                                    sx={{height: 8, borderRadius: 5}}
                                />
                            </>
                        )}
                    </Box>
                    <IconButton
                        aria-label={`${expandedAccordion.includes(listId) ? 'Comprimi' : 'Espandi'} lista ${listName}`}
                        aria-expanded={expandedAccordion.includes(listId)}
                        onClick={(e) => {
                            e.stopPropagation();
                            toggleCollapse(listId);
                        }}>
                        {expandedAccordion.includes(listId) ? <ExpandLessIcon/> : <ExpandMoreIcon/>}
                    </IconButton>
                </Box>
                <Collapse in={expandedAccordion.includes(listId)} timeout="auto" unmountOnExit>
                    <Box sx={{p: {xs: 1, sm: 2}}}>
                        {formAspectCaption}
                        <MaterialReactTable table={list}/>
                    </Box>
                </Collapse>
            </Box>
        );
    });
});
