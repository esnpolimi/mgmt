import {Typography, Box, Alert, CircularProgress} from '@mui/material';

const StatusBanner = ({message, state, successText, errorText, loadingText, bannerRef}) => {
    return (
        <Box
            ref={bannerRef}
            tabIndex={-1}
            sx={{
                mt: 2,
                mb: 2,
                width: '100%',
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                textAlign: 'center',
                p: 2,
                borderRadius: 5,
                boxShadow: 3,
                bgcolor: 'background.paper',
                '&:focus': {outline: '3px solid #1565c0', outlineOffset: '2px'},
            }}>
            {state === 'loading' && (
                <Box role="status" aria-live="polite" sx={{display: 'flex', alignItems: 'center', gap: 1.5, py: 1}}>
                    <CircularProgress size={22} aria-hidden="true"/>
                    <Typography>{loadingText || 'Loading...'}</Typography>
                </Box>
            )}

            {state === 'success' && (<>
                <Alert severity="success" sx={{width: '100%', mb: 1}}>
                    {message || 'Success!'}
                </Alert>
                {successText && <Typography>{successText}</Typography>}
            </>)}

            {state === 'error' && (<>
                <Alert severity="error" sx={{width: '100%', mb: 1}}>
                    {message || 'An error occurred'}
                </Alert>
                {errorText && <Typography>{errorText}</Typography>}
            </>)}
        </Box>
    );
};

export default StatusBanner;