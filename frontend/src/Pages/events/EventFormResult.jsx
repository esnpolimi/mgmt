import {useLocation, useParams, useNavigate} from 'react-router-dom';
import {Container, Typography, Box, Button, Alert} from '@mui/material';
import PaymentIcon from '@mui/icons-material/Payment';
import WhatsAppGroupCard from '../../Components/events/WhatsAppGroupCard';

export default function EventFormResult() {
    const {id} = useParams();
    const location = useLocation();
    const navigate = useNavigate();

    const navState = location.state || {};
    const paymentError = !!navState.paymentError;
    const paymentBlocked = !!navState.paymentBlocked;
    const subscriptionId = navState.subscriptionId || new URLSearchParams(location.search).get('subscription_id');
    const assignedList = navState.assignedList || localStorage.getItem('sumup_last_assigned_list');
    const paid = !!navState.paid;
    const noPayment = !!navState.noPayment;
    const paymentRequired = !!navState.paymentRequired;
    const paymentBlockedMessage = navState.paymentBlockedMessage || 'Online payment is unavailable until you renew your ESNcard.';
    const accessToken = navState.accessToken;
    // Stable URL issued by the server only to eligible subscribers (free event, or paid and in the Main List)
    const whatsappLinkUrl = navState.whatsappLinkUrl;
    const showWhatsappPending = paid && !whatsappLinkUrl && !!navState.whatsappEnabled && !navState.isMainList;

    // Build concise banner
    let bannerMessage = '';
    let bannerState = 'info';

    if (!subscriptionId) {
        bannerMessage = 'Missing subscription identifier.';
        bannerState = 'error';
    } else if (paid) {
        bannerMessage = `Subscription confirmed${assignedList ? ` - ${assignedList}` : ''}.`;
        bannerState = 'success';
    } else if (noPayment) {
        bannerMessage = `Subscription successful${assignedList ? ` - ${assignedList}` : ''}.`;
        bannerState = 'success';
    } else if (paymentRequired) {
        bannerMessage = 'Subscription saved. Check your email for the payment link.';
        bannerState = 'info';
    } else if (!paymentError) {
        bannerMessage = 'Subscription submitted.';
        bannerState = 'info';
    }
    // paymentError and paymentBlocked use dedicated alerts.

    const retryNavigate = () => navigate(`/event/${id}/formlogin`);
    const goToPayment = () => navigate(`/event/${id}/pay?subscriptionId=${subscriptionId}`, {
        state: {subscriptionId, assignedList, accessToken}
    });

    // Show the Pay Now button only when payment is pending (not yet paid, no error, checkout expected)
    const showPayButton = paymentRequired && subscriptionId && !paid && !paymentError && !paymentBlocked;

    return (
        <Container component="main" maxWidth="sm">
            <Box sx={{mt: {xs: 2, sm: 4}, display: 'flex', flexDirection: 'column', alignItems: 'center', textAlign: 'center', p: {xs: 1, sm: 3}, gap: 2}}>
                <Typography variant="h4" component="h1" gutterBottom>Event Subscription</Typography>
                {bannerMessage && !paymentError && (
                    <Alert
                        sx={{width:'100%', alignItems:'center', justifyContent:'center'}}
                        severity={bannerState === 'success' ? 'success' : bannerState === 'error' ? 'error' : 'info'}
                    >
                        {bannerMessage}
                    </Alert>
                )}
                {whatsappLinkUrl && <WhatsAppGroupCard url={whatsappLinkUrl}/>}
                {showWhatsappPending && (
                    <Alert severity="info" sx={{width: '100%'}}>
                        You are not in the main list yet: you will receive the WhatsApp group link by email if a spot
                        opens up for you.
                    </Alert>
                )}
                {paymentError && (
                    <Alert severity="warning" sx={{width:'100%'}}>
                        Subscription saved. Online payment currently unavailable. Please contact us at informatica@esnpolimi.it
                    </Alert>
                )}
                {paymentBlocked && (
                    <Alert severity="warning" sx={{width:'100%'}}>
                        Subscription saved. {paymentBlockedMessage}
                    </Alert>
                )}
                {showPayButton && (
                    <>
                        <Typography variant="body2" color="text.secondary">OR</Typography>
                        <Button
                            variant="contained"
                            color="primary"
                            size="large"
                            startIcon={<PaymentIcon />}
                            onClick={goToPayment}
                            sx={{mt:1}}
                        >
                            Pay now
                        </Button>
                    </>
                )}
                {bannerState === 'error' && (
                    <Button variant="contained" sx={{mt:1}} onClick={retryNavigate}>Start Over</Button>
                )}
                <Typography variant="caption">
                    Confirmation email sent.
                </Typography>
            </Box>
        </Container>
    );
}
