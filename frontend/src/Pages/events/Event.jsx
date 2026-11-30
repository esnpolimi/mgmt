import React, {useEffect, useState} from 'react';
import {useLocation, useNavigate, useParams} from 'react-router-dom';
import Sidebar from "../../Components/Sidebar";
import {
    Box,
    Button,
    Card,
    CardContent,
    Chip,
    CircularProgress,
    Dialog,
    DialogActions,
    DialogContent,
    DialogTitle,
    Divider,
    IconButton,
    Typography,
    Grid
} from "@mui/material";
import ArrowBackIcon from '@mui/icons-material/ArrowBack';
import CalendarTodayIcon from '@mui/icons-material/CalendarToday';
import DescriptionIcon from '@mui/icons-material/Description';
import Groups2Icon from '@mui/icons-material/Groups2';
import EuroIcon from '@mui/icons-material/Euro';
import AdjustIcon from '@mui/icons-material/Adjust';
import Loader from "../../Components/Loader";
import {fetchCustom, defaultErrorHandler} from "../../api/api";
import EditIcon from "@mui/icons-material/Edit";
import EventModal from "../../Components/events/EventModal";
import CustomEditor from '../../Components/CustomEditor';
import Popup from "../../Components/Popup";
import SubscriptionModal from "../../Components/events/SubscriptionModal";
import MoveToListModal from "../../Components/events/MoveToListModal";
import ReimburseDepositsModal from "../../Components/events/ReimburseDepositsModal";
import ReimburseSelectionModal from "../../Components/events/ReimburseSelectionModal";
import PrintableLiberatorieModal from "../../Components/events/PrintableLiberatorieModal";
import dayjs from "dayjs";
import FestivalIcon from "@mui/icons-material/Festival";
import AddCardIcon from '@mui/icons-material/AddCard';
import RefreshIcon from "@mui/icons-material/Refresh";
import {useAuth} from "../../Context/AuthContext";
import EditAnswersModal from "../../Components/events/EditAnswersModal";
import EventListAccordions from "../../Components/events/EventListAccordions";
import PaymentIcon from '@mui/icons-material/Payment';
import AccessTimeIcon from '@mui/icons-material/AccessTime';
import ContentCopyIcon from '@mui/icons-material/ContentCopy';
import StarIcon from '@mui/icons-material/Star';


export default function Event() {
    const {user} = useAuth();
    const canChangeTransactions = user?.permissions.includes("change_transaction");
    const canChangeEvent = user?.permissions.includes("change_event");
    const canChangeSubscription = user?.permissions.includes("change_subscription");
    const isBoardMember = user?.groups?.includes("Board");
    const {id} = useParams();
    const location = useLocation();
    const navigate = useNavigate();
    const [eventModalOpen, setEventModalOpen] = useState(false);
    const [subscriptionModalOpen, setSubscriptionModalOpen] = useState(false);
    const [moveToListModalOpen, setMoveToListModalOpen] = useState(false);
    const [reimburseDepositsModalOpen, setReimburseDepositsModalOpen] = useState(false);
    const [reimburseSelectionModalOpen, setReimburseSelectionModalOpen] = useState(false);
    const [printableLiberatorieModalOpen, setPrintableLiberatorieModalOpen] = useState(false);
    const [printableLiberatorieListId, setPrintableLiberatorieListId] = useState(null);
    const [selectedRows, setSelectedRows] = useState([]);
    const [isLoading, setLoading] = useState(true);
    const [popup, setPopup] = useState(null);
    const [data, setData] = useState(null);
    // Try to get event from location state, if not available we'll fetch it using ID
    const eventFromState = location.state?.event;
    // States for subscription management
    const [selectedList, setSelectedList] = useState(null);
    const [subscription, setSubscription] = useState(null);
    const [subscriptionIsEdit, setSubscriptionIsEdit] = useState(null);
    const [reimburseDepositsListId, setReimburseDepositsListId] = useState(null);
    const [singleSubToReimburse, setSingleSubToReimburse] = useState(null);
    const [editAnswersModalOpen, setEditAnswersModalOpen] = useState(false);
    const [editAnswersSubscription, setEditAnswersSubscription] = useState(null);
    const [paymentLinkDialog, setPaymentLinkDialog] = useState({
        open: false,
        subscriptions: [],
        sending: false,
    });
    const hasDeposit = data?.deposit > 0;
    const hasQuota = data?.cost > 0;

    useEffect(() => {
        setLoading(true);
        setData(null);
        const eventId = id || eventFromState?.id;
        void fetchCustom("GET", `/event/${eventId}/`, {
            onSuccess: (data) => setData(data),
            onError: (responseOrError) => defaultErrorHandler(responseOrError, setPopup),
            onFinally: () => setLoading(false)
        });
    }, [id, eventFromState]);

    const refreshEventData = () => {
        setLoading(true);
        void fetchCustom("GET", `/event/${data.id}/`, {
            onSuccess: (data) => {
                setData(data);
            },
            onError: (responseOrError) => {
                void defaultErrorHandler();
                navigate('/events/');
            },
            onFinally: () => setLoading(false)
        });
    };

    const handleOpenEventModal = () => {
        setEventModalOpen(true);
    };

    const handleCloseEventModal = (success, message) => {
        setEventModalOpen(false);
        if (success && message === 'deleted') {
            navigate('/events/');
            return;
        }
        if (success) {
            setPopup({message: "Evento modificato con successo!", state: "success", id: Date.now()});
            refreshEventData();
        }
    };

    const handleCloseSubscriptionModal = (success, message) => {
        setSubscriptionModalOpen(false);
        if (success) {
            setPopup({message: message, state: "success", id: Date.now()});
            refreshEventData();
        }
        setSelectedList(null);
    };

    const handleSubscriptionStatus = () => {
        if (!data) return {chip: <Chip label="Loading..." variant="outlined" size="medium"/>, isActive: false};

        const now = dayjs();
        const startDateTime = data.subscription_start_date ? dayjs(data.subscription_start_date) : null;
        const endDateTime = data.subscription_end_date ? dayjs(data.subscription_end_date) : null;

        let color = "error";
        let isActive = false;

        if (startDateTime && endDateTime) {
            if (now.isAfter(startDateTime) && now.isBefore(endDateTime)) {
                color = "success";
                isActive = true;
            } else if (now.isBefore(startDateTime)) {
                color = "warning";
            }
        }

        let startText = data.subscription_start_date ? dayjs(data.subscription_start_date).format('DD/MM/YYYY HH:mm') : 'Inizio non specificato';
        let endText = data.subscription_end_date ? dayjs(data.subscription_end_date).format('DD/MM/YYYY HH:mm') : 'Fine non specificata';

        return {
            chip: (
                <Chip
                    label={startText + ' - ' + endText}
                    color={color}
                    variant="outlined"
                    size="medium"
                    sx={{maxWidth: '100%', height: 'auto', '& .MuiChip-label': {whiteSpace: 'normal', py: 0.5}}}
                />
            ),
            isActive
        };
    };

    // Handlers for EventListAccordions component
    const handleOpenSubscriptionModal = (listId) => {
        setSelectedList(listId);
        setSubscription(null);
        setSubscriptionIsEdit(false);
        setSubscriptionModalOpen(true);
    };

    const handleEditSubscription = (subscriptionId) => {
        const subscription = data.subscriptions.find(sub => sub.id === subscriptionId) || null;
        setSelectedList(subscription?.list_id || null); // Set the listId from the subscription
        setSubscription(subscription);
        setSubscriptionIsEdit(true);
        setSubscriptionModalOpen(true);
    };

    const handleMoveToList = (selectedRows, listId) => {
        setSelectedRows(selectedRows);
        setSelectedList(listId);
        setMoveToListModalOpen(true);
    };

    const handleOpenReimburseDeposits = (subscription, listId) => {
        setSingleSubToReimburse(subscription || null);
        setReimburseDepositsListId(listId);
        setReimburseDepositsModalOpen(true);
    };

    const handleOpenReimburseMenu = (subscription) => {
        setSingleSubToReimburse(subscription);
        setReimburseSelectionModalOpen(true);
    };


    const handleOpenPrintableLibetatorie = (listId) => {
        setPrintableLiberatorieListId(listId);
        setPrintableLiberatorieModalOpen(true);
    };

    const handleOpenEditAnswers = (subscription) => {
        setEditAnswersSubscription(subscription);
        setEditAnswersModalOpen(true);
    }

    // Add missing modal close handlers
    const handleCloseMoveToListModal = (success, message) => {
        setMoveToListModalOpen(false);
        if (success) {
            setPopup({message: message, state: "success", id: Date.now()});
            refreshEventData();
        }
        setSelectedRows([]);
        setSelectedList(null);
    };

    const handleCloseRemburseDepositsModal = (success, message) => {
        setReimburseDepositsModalOpen(false);
        if (success) {
            setPopup({message: message, state: "success", id: Date.now()});
            refreshEventData();
        }
        setReimburseDepositsListId(null);
        setSingleSubToReimburse(null);
    };

    const handleCloseReimburseSelectionModal = (success, message) => {
        setReimburseSelectionModalOpen(false);
        if (success) {
            setPopup({message: message, state: "success", id: Date.now()});
            refreshEventData();
        }
        setSingleSubToReimburse(null);
    };


    const handleCloseEditAnswersModal = (success, message) => {
        setEditAnswersModalOpen(false);
        if (success) {
            setPopup({message: message, state: "success", id: Date.now()});
            refreshEventData();
        }
        setEditAnswersSubscription(null);
    };

    // Add handler for copying form link
    const handleCopyFormLink = () => {
        const url = window.location.origin + `/event/${data.id}/formlogin/`;
        navigator.clipboard.writeText(url).then(() => {
            setPopup({message: "Link del form copiato!", state: "success", id: Date.now()});
        }).catch(() => {
            setPopup({message: "Impossibile copiare il link del form.", state: "error", id: Date.now()});
        });
    };

    const isUnpaidSubscription = (sub) => {
        if (!sub || sub.sumup_transaction_id) return false;
        return (
            sub.status_quota === 'pending' ||
            sub.status_cauzione === 'pending' ||
            (Number(sub.services_total || 0) > 0 && sub.status_services === 'pending')
        );
    };

    const getRecipientEmail = (sub) => (
        sub?.profile?.email || sub?.additional_data?.form_email || sub?.additional_data?.external_email || ''
    );

    const handleOpenSendPaymentLinks = (subs) => {
        const list = Array.isArray(subs) ? subs : [subs];
        setPaymentLinkDialog({
            open: true,
            subscriptions: list,
            sending: false,
        });
    };

    const handleClosePaymentLinkDialog = () => {
        if (paymentLinkDialog.sending) return;
        setPaymentLinkDialog({open: false, subscriptions: [], sending: false});
    };

    const handleConfirmSendPaymentLinks = async () => {
        const allSelected = paymentLinkDialog.subscriptions || [];
        const eligible = allSelected.filter(s => isUnpaidSubscription(s) && getRecipientEmail(s));
        if (eligible.length === 0) {
            setPopup({
                message: "Nessuna iscrizione idonea selezionata (tutte già pagate o senza email).",
                state: "warning",
                id: Date.now()
            });
            handleClosePaymentLinkDialog();
            return;
        }

        setPaymentLinkDialog(prev => ({...prev, sending: true}));

        if (eligible.length === 1) {
            const target = eligible[0];
            await fetchCustom("POST", `/subscription/${target.id}/send_payment_link/`, {
                body: {},
                onSuccess: (resp) => {
                    setPaymentLinkDialog({open: false, subscriptions: [], sending: false});
                    const email = resp?.recipient || getRecipientEmail(target);
                    setPopup({
                        message: `${resp?.message || "Link di pagamento inviato."} (${email})`,
                        state: "success",
                        id: Date.now()
                    });
                    if (resp?.new_checkout_created) {
                        refreshEventData();
                    }
                },
                onError: async (err) => {
                    setPaymentLinkDialog({open: false, subscriptions: [], sending: false});
                    if (err?.json) {
                        try {
                            const json = await err.json();
                            if (json?.already_paid) {
                                refreshEventData();
                            }
                            setPopup({
                                message: json?.error || json?.message || "Errore durante l'invio del link di pagamento.",
                                state: json?.already_paid ? "warning" : "error",
                                id: Date.now()
                            });
                            return;
                        } catch {
                            // fall through to defaultErrorHandler
                        }
                    }
                    void defaultErrorHandler(err, setPopup);
                }
            });
            return;
        }

        await fetchCustom("POST", `/send-payment-links/`, {
            body: {
                subscriptionIds: eligible.map(s => s.id),
            },
            onSuccess: (resp) => {
                setPaymentLinkDialog({open: false, subscriptions: [], sending: false});
                const sentCount = resp?.sent_count || 0;
                const newCount = resp?.new_checkout_count || 0;
                const skippedCount = (resp?.skipped_count || 0) + (allSelected.length - eligible.length);
                const failedCount = resp?.failed_count || 0;

                const parts = [`Inviati ${sentCount} link di pagamento`];
                if (newCount > 0) parts[0] += ` (${newCount} nuovi checkout generati)`;
                if (skippedCount > 0) parts.push(`${skippedCount} saltate (già pagate o senza email)`);
                if (failedCount > 0) parts.push(`${failedCount} non riuscite`);

                let state = "success";
                if (failedCount > 0 && sentCount === 0) state = "error";
                else if (failedCount > 0 || skippedCount > 0) state = "warning";
                setPopup({message: parts.join(' · '), state, id: Date.now()});

                const reconciledRemote = (resp?.skipped || []).some(item => item.reconciled_remote);
                if (newCount > 0 || reconciledRemote) {
                    refreshEventData();
                }
            },
            onError: (err) => {
                setPaymentLinkDialog({open: false, subscriptions: [], sending: false});
                void defaultErrorHandler(err, setPopup);
            }
        });
    };

    // Derive edit permission: organizers OR Board (explicit change_event permission always needed)
    const currentProfileId = user?.profile?.id ?? user?.profile_id ?? user?.id;
    const isOrganizer = Array.isArray(data?.organizers) && data.organizers.some(o => o.profile === currentProfileId);
    const isLeadOrganizer = Array.isArray(data?.organizers) && data.organizers.some(o => o.profile === currentProfileId && o.is_lead);
    // Widen permissions: Board or Organizer can edit even without explicit change_event
    const canEditEvent = Boolean(canChangeEvent && (isBoardMember || isOrganizer));
    // Widen subscription permissions: Board or Organizer can manage subs even without explicit permission
    const canManageSubscriptions = Boolean(canChangeSubscription || isBoardMember || isOrganizer);

    return (
        <Box>
            <Sidebar/>
            {eventModalOpen && <EventModal
                open={eventModalOpen}
                onClose={handleCloseEventModal}
                event={{
                    ...data,
                    date: data.date ? dayjs(data.date) : null,
                    subscription_start_date: data.subscription_start_date ? dayjs(data.subscription_start_date) : null,
                    subscription_end_date: data.subscription_end_date ? dayjs(data.subscription_end_date) : null
                }}
                isEdit={true}
            />}
            {subscriptionModalOpen && <SubscriptionModal
                open={subscriptionModalOpen}
                onClose={handleCloseSubscriptionModal}
                event={data}
                listId={selectedList}
                subscription={subscription}
                isEdit={subscriptionIsEdit}
            />}
            {moveToListModalOpen && <MoveToListModal
                open={moveToListModalOpen}
                onClose={handleCloseMoveToListModal}
                selectedRows={selectedRows}
                event={data}
                listId={selectedList}
            />}
            {reimburseDepositsModalOpen && (
                <ReimburseDepositsModal
                    open={reimburseDepositsModalOpen}
                    onClose={handleCloseRemburseDepositsModal}
                    event={data}
                    listId={reimburseDepositsListId}
                    subscription={singleSubToReimburse}
                    refreshEventData={refreshEventData}
                />
            )}
            {reimburseSelectionModalOpen && (
                <ReimburseSelectionModal
                    open={reimburseSelectionModalOpen}
                    onClose={handleCloseReimburseSelectionModal}
                    onRefresh={refreshEventData}
                    event={data}
                    subscription={singleSubToReimburse}
                    isBoardMember={isBoardMember}
                />
            )}
            {printableLiberatorieModalOpen && (
                <PrintableLiberatorieModal
                    open={printableLiberatorieModalOpen}
                    onClose={() => setPrintableLiberatorieModalOpen(false)}
                    event={data}
                    listId={printableLiberatorieListId}
                />
            )}
            {editAnswersModalOpen && (
                <EditAnswersModal
                    open={editAnswersModalOpen}
                    onClose={handleCloseEditAnswersModal}
                    event={data}
                    subscription={editAnswersSubscription}
                />
            )}
            <Box component="main" sx={{mx: {xs: 2, sm: '5%'}, mb: 4}}>
                {isLoading && <Loader/>}
                {!isLoading && !data && (
                    <Box>
                        <Typography color="error">Impossibile caricare l'evento.</Typography>
                        <Button onClick={() => navigate('/events/')}>Torna alla lista eventi</Button>
                    </Box>
                )}
                {!isLoading && data && (<>
                        <Box sx={{display: 'flex', alignItems: 'center', mb: {xs: 2, sm: 4}, gap: 1}}>
                            <IconButton
                                aria-label="Torna alla lista eventi"
                                onClick={() => {
                                    navigate('/events/');
                                }}
                                sx={{mr: {xs: 0, sm: 1}}}><ArrowBackIcon/></IconButton>
                            <FestivalIcon aria-hidden="true" sx={{mr: {xs: 0.5, sm: 1}, flexShrink: 0}}/>
                            <Typography variant="h4" component="h1" sx={{wordBreak: 'break-word', flex: 1, minWidth: 0}}>Evento - {data.name}</Typography>
                            <IconButton onClick={refreshEventData}
                                        aria-label="Aggiorna evento"
                                        title="Aggiorna"
                                        disabled={isLoading}>
                                <RefreshIcon/>
                            </IconButton>
                        </Box>
                        <Card elevation={3} sx={{mt: {xs: 2, sm: 5}, mb: 4, borderRadius: 2, overflow: 'hidden'}}>
                            <CardContent>
                                <Grid container spacing={3}>
                                    <Grid size={{xs: 12, sm: 6, md: 3}}>
                                        <Box sx={{display: 'flex', alignItems: 'center'}}>
                                            <CalendarTodayIcon sx={{color: 'primary.main', mr: 1}}/>
                                            <Typography variant="h6" component="div">Data</Typography>
                                        </Box>
                                        <Typography variant="body1" color="text.secondary" sx={{mt: 2}}>
                                            {data.date ? dayjs(data.date).format('DD/MM/YYYY') : 'Data non specificata'}
                                        </Typography>
                                    </Grid>
                                    <Grid size={{xs: 12, sm: 6, md: 3}}>
                                        <Box sx={{display: 'flex', alignItems: 'center'}}>
                                            <EuroIcon sx={{color: 'primary.main', mr: 1}}/>
                                            <Typography variant="h6" component="div">Costo</Typography>
                                        </Box>
                                        <Typography variant="body1" color="text.secondary" sx={{mt: 2}}>
                                            {hasQuota ? `€ ${data.cost}` : 'Evento gratuito'}
                                        </Typography>
                                    </Grid>
                                    <Grid size={{xs: 12, sm: 6, md: 3}}>
                                        <Box sx={{display: 'flex', alignItems: 'center'}}>
                                            <AddCardIcon sx={{color: 'primary.main', mr: 1}}/>
                                            <Typography variant="h6" component="div">Cauzione</Typography>
                                        </Box>
                                        <Typography variant="body1" color="text.secondary" sx={{mt: 2}}>
                                            {hasDeposit ? `€ ${data.deposit}` : 'Nessuna cauzione'}
                                        </Typography>
                                    </Grid>
                                    <Grid size={{xs: 12, sm: 6, md: 3}}>
                                        <Box sx={{display: 'flex', alignItems: 'center'}}>
                                            <AdjustIcon sx={{color: 'primary.main', mr: 1}}/>
                                            <Typography variant="h6" component="div">Periodo Iscrizioni</Typography>
                                        </Box>
                                        <Box sx={{display: 'flex', alignItems: 'center', mt: 2}}>
                                            {handleSubscriptionStatus().chip}
                                        </Box>
                                    </Grid>
                                    <Grid size={{xs: 12}}>
                                        <Box sx={{display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 1}}>
                                            <Chip
                                                label={data.is_a_bando ? "Evento a Bando" : "Evento non a Bando"}
                                                color={data.is_a_bando ? "success" : "error"}
                                                sx={{mr: 1, mb: 1}}
                                            />
                                            {data.is_allow_external && (
                                                <Chip label="Iscrizione Esterni Consentita" color="success"
                                                      sx={{mr: 1, mb: 1}}/>
                                            )}
                                            {/* Show yellow chip if reimbursements_by_organizers_only */}
                                            {data.reimbursements_by_organizers_only && (
                                                <Chip
                                                    label="Rimborsi limitati agli Organizzatori"
                                                    color="warning"
                                                    sx={{mr: 1, mb: 1}}
                                                />
                                            )}
                                            {/* Show yellow chip if visible_to_board_only */}
                                            {data.visible_to_board_only && (
                                                <Chip
                                                    label="Solo Board Members"
                                                    color="warning"
                                                    sx={{mr: 1, mb: 1}}
                                                />
                                            )}
                                            {/* Show if event has a form */}
                                            {data.enable_form && (
                                                <Box sx={{display: 'flex', alignItems: 'center', mr: 1, mb: 1}}>
                                                    <Chip
                                                        icon={<EditIcon/>}
                                                        label="Form Iscrizioni Attivo"
                                                        color="success"
                                                        sx={{mr: 1}}
                                                        deleteIcon={
                                                            <ContentCopyIcon
                                                                sx={{cursor: 'pointer'}}
                                                                titleAccess="Copia Link"
                                                            />
                                                        }
                                                        onDelete={handleCopyFormLink}
                                                    />
                                                </Box>
                                            )}
                                            {/* Show if form is programmed to open at a specific time */}
                                            {data.enable_form && data.form_programmed_open_time && (() => {
                                                const openTime = dayjs(data.form_programmed_open_time);
                                                const now = dayjs();
                                                const isOpen = now.isAfter(openTime) || now.isSame(openTime);
                                                return (
                                                    <Chip
                                                        icon={<AccessTimeIcon/>}
                                                        label={
                                                            "Apertura Form: " +
                                                            openTime.format('DD/MM/YYYY HH:mm')
                                                        }
                                                        color={isOpen ? "success" : "warning"}
                                                        sx={{mr: 1, mb: 1}}
                                                    />
                                                );
                                            })()}
                                            {/* Show if online payment is enabled */}
                                            {data.enable_form && (
                                                <Chip
                                                    icon={<PaymentIcon/>}
                                                    label={data.allow_online_payment ? "Pagamento Online Abilitato" : "Pagamento Online Disabilitato"}
                                                    color={data.allow_online_payment ? "success" : "error"}
                                                    sx={{mr: 1, mb: 1}}
                                                />
                                            )}
                                        </Box>
                                    </Grid>
                                    <Grid size={{xs: 12}}>
                                        <Divider sx={{my: 1}}/>
                                        <Box sx={{display: 'flex', alignItems: 'center', mt: 2}}>
                                            <DescriptionIcon sx={{color: 'primary.main', mr: 1}}/>
                                            <Typography variant="h6" component="div">Descrizione</Typography>
                                        </Box>
                                        <div data-color-mode="light" style={{marginTop: 10}}>
                                            <CustomEditor
                                                value={data.description || 'Nessuna descrizione disponibile'}
                                                readOnly={true}
                                            />
                                        </div>
                                    </Grid>

                                    {/* --- Organizzatori section (clickable chips) --- */}
                                    <Grid size={{xs: 12}}>
                                        <Divider sx={{my: 1}}/>
                                        <Box sx={{display: 'flex', alignItems: 'center', mt: 2}}>
                                            <Groups2Icon sx={{color: 'primary.main', mr: 1}}/>
                                            <Typography variant="h6" component="div">Organizzatori</Typography>
                                        </Box>
                                        {Array.isArray(data.organizers) && data.organizers.length > 0 ? (
                                            <Box sx={{display: 'flex', flexWrap: 'wrap', gap: 1.5, mt: 1}}>
                                                {data.organizers.map((o) => (
                                                    <Chip
                                                        key={`${o.profile}-${o.is_lead ? 'lead' : 'org'}`}
                                                        icon={o.is_lead ? <StarIcon/> : undefined}
                                                        label={o.profile_name || `ID ${o.profile}`}
                                                        color={o.is_lead ? 'primary' : 'default'}
                                                        variant={o.is_lead ? 'filled' : 'outlined'}
                                                        clickable
                                                        onClick={() => window.open(`/profile/${o.profile}/`, '_blank')}
                                                        title="Apri pagina profilo"
                                                    />
                                                ))}
                                            </Box>
                                        ) : (
                                            <Typography variant="body2" color="text.secondary" sx={{mt: 1}}>
                                                Nessun organizzatore registrato
                                            </Typography>
                                        )}
                                    </Grid>
                                    {/* --- End Organizzatori section --- */}

                                    <Grid size={{xs: 12}}>
                                        <Divider sx={{my: 1}}/>
                                        <Box sx={{display: 'flex', alignItems: 'center', mt: 2}}>
                                            <EditIcon sx={{color: 'primary.main', mr: 1}}/>
                                            <Typography variant="h6" component="div">Azioni</Typography>
                                        </Box>
                                        <Button
                                            sx={{mt: 2}}
                                            variant="contained"
                                            color="primary"
                                            onClick={handleOpenEventModal}
                                            disabled={!canEditEvent}
                                        >
                                            Modifica Evento
                                        </Button>
                                        {!canEditEvent && (
                                            <Typography variant="body2" color="text.secondary" sx={{mt: 1}}>
                                                Solo gli Organizzatori dell&apos;evento e i Board Members possono modificare questo evento.
                                            </Typography>
                                        )}
                                    </Grid>
                                    <Grid size={{xs: 12}}>
                                        <Divider sx={{my: 1}}/>
                                        <Box sx={{mt: 2}}>
                                            <Typography variant="h6" component="div" sx={{mb: 2}}>Liste</Typography>
                                            <EventListAccordions
                                                data={data}
                                                onOpenSubscriptionModal={handleOpenSubscriptionModal}
                                                onEditSubscription={handleEditSubscription}
                                                onMoveToList={handleMoveToList}
                                                onOpenReimburseDeposits={handleOpenReimburseDeposits}
                                                onOpenReimburseMenu={handleOpenReimburseMenu}
                                                onOpenPrintableLibetatorie={handleOpenPrintableLibetatorie}
                                                onOpenEditAnswers={handleOpenEditAnswers}
                                                onSendPaymentLinks={handleOpenSendPaymentLinks}
                                                sendingPaymentLink={paymentLinkDialog.sending}
                                                canChangeSubscription={canManageSubscriptions}
                                                canChangeTransactions={canChangeTransactions}
                                                isBoardMember={isBoardMember}
                                                isOrganizer={isOrganizer}
                                                isLeadOrganizer={isLeadOrganizer}
                                            />
                                        </Box>
                                    </Grid>
                                </Grid>
                            </CardContent>
                        </Card>
                    </>
                )}
                {popup && <Popup key={popup.id} message={popup.message} state={popup.state}/>}
                <Dialog
                    open={paymentLinkDialog.open}
                    onClose={handleClosePaymentLinkDialog}
                    maxWidth="sm"
                    fullWidth
                >
                    <DialogTitle>Invia Link di Pagamento</DialogTitle>
                    <DialogContent>
                        {(() => {
                            const selected = paymentLinkDialog.subscriptions || [];
                            const eligible = selected.filter(s => isUnpaidSubscription(s) && getRecipientEmail(s));
                            const skippedPaid = selected.filter(s => !isUnpaidSubscription(s)).length;
                            const skippedNoEmail = selected.filter(s => isUnpaidSubscription(s) && !getRecipientEmail(s)).length;
                            return (
                                <Box sx={{display: 'flex', flexDirection: 'column', gap: 1.5, pt: 0.5}}>
                                    {eligible.length === 1 ? (
                                        <Typography variant="body1">
                                            Invierai il link di pagamento online a{' '}
                                            <b>{eligible[0].profile_name || eligible[0].external_name || `Iscrizione #${eligible[0].id}`}</b>{' '}
                                            ({getRecipientEmail(eligible[0])}).
                                        </Typography>
                                    ) : (
                                        <Typography variant="body1">
                                            Invierai il link di pagamento online a <b>{eligible.length}</b> iscritti non ancora pagati.
                                        </Typography>
                                    )}
                                    {(skippedPaid > 0 || skippedNoEmail > 0) && (
                                        <Typography variant="body2" color="text.secondary">
                                            Saranno escluse:{' '}
                                            {[
                                                skippedPaid > 0 ? `${skippedPaid} già pagate` : null,
                                                skippedNoEmail > 0 ? `${skippedNoEmail} senza email` : null,
                                            ].filter(Boolean).join(', ')}.
                                        </Typography>
                                    )}
                                    <Typography variant="body2" color="text.secondary">
                                        Se il link precedente è scaduto o fallito su SumUp, ne verrà generato automaticamente uno nuovo.
                                    </Typography>
                                </Box>
                            );
                        })()}
                    </DialogContent>
                    <DialogActions>
                        <Button onClick={handleClosePaymentLinkDialog} color="secondary" disabled={paymentLinkDialog.sending}>
                            Annulla
                        </Button>
                        <Button
                            onClick={handleConfirmSendPaymentLinks}
                            color="primary"
                            variant="contained"
                            disabled={paymentLinkDialog.sending}
                            startIcon={paymentLinkDialog.sending ? <CircularProgress size={16} color="inherit"/> : null}
                        >
                            {paymentLinkDialog.sending ? 'Invio...' : 'Invia'}
                        </Button>
                    </DialogActions>
                </Dialog>
            </Box>
        </Box>
    );
}
