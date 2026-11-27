import React, {useRef, useState} from 'react';
import {Box, Button, FormControl, FormHelperText, InputLabel, MenuItem, Select, TextField, Typography, Grid} from '@mui/material';
import {LocalizationProvider, DatePicker} from '@mui/x-date-pickers';
import {AdapterDayjs} from '@mui/x-date-pickers/AdapterDayjs';
import dayjs from 'dayjs';
import {Checkbox, FormControlLabel} from '@mui/material';
import {ToggleButton, ToggleButtonGroup} from '@mui/material';
import FormLabel from '@mui/material/FormLabel';
import 'dayjs/locale/en-gb';
import {green} from '@mui/material/colors';
import CheckCircleOutlineIcon from '@mui/icons-material/CheckCircleOutline';
import {defaultErrorHandler, fetchCustom} from "../api/api";
import countryCodes from "../data/countryCodes.json";
import StatusBanner from '../Components/StatusBanner';
import Link from '@mui/material/Link';
import CircularProgress from '@mui/material/CircularProgress';
import LoginIcon from '@mui/icons-material/Login';
import CheckIcon from "@mui/icons-material/Check";
import CloseIcon from "@mui/icons-material/Close";
import logo from '../assets/esnpolimi-logo.png';

export default function ErasmusForm() {
    const [isSubmitted, setSubmitted] = React.useState(false)
    const [sameWAasPhone, setSameWAasPhone] = React.useState(true);
    const [statusMessage, setStatusMessage] = useState(null);
    const [isLoading, setIsLoading] = useState(false);
    const bannerRef = useRef(null);

    // Add checkbox state and error state
    const [checkboxes, setCheckboxes] = useState({
        acceptStatute: false,
        acceptPurposes: false,
        acceptRegulation: false,
        acceptPrivacy: false,
    });
    const [checkboxErrors, setCheckboxErrors] = useState({
        acceptStatute: false,
        acceptPurposes: false,
        acceptRegulation: false,
        acceptPrivacy: false,
    });

    const links = {
        statute: "https://drive.google.com/file/d/1b0gpA3x9yRuAcdEWQyc9KvrnZzm0l-dB/view?usp=sharing", // In English
        regulation: "https://drive.google.com/file/d/1_s0uBvqfOLRz5rQp1EEeNgtxRjs7Pgxy/view?usp=sharing", // In English
        privacy: "https://drive.google.com/file/d/12LY0y49cCyjqdF0RotsO6srHrGkinNln/view?usp=sharing" // In English
    };

    const [formData, setFormData] = React.useState({
        name: '',
        surname: '',
        email: '',
        email_confirm: '',
        birthdate: null,
        country: '',
        phone_prefix: '+39',
        phone_number: '',
        whatsapp_prefix: '+39',
        whatsapp_number: '',
        person_code: '',
        domicile: '',
        course: '',
        document_type: 'ID Card',
        document_number: '',
        document_expiration: null,
        matricola_number: '',
        matricola_expiration: dayjs(),
        is_esner: false,
        mobility_semesters: 1,
        starting_semester: 'autumn' // 'autumn' or 'spring'
    });



    const initialFormErrors = {
        email: [false, ''],
        email_confirm: [false, ''],
        name: [false, ''],
        surname: [false, ''],
        birthdate: [false, ''],
        country: [false, ''],
        phone_prefix: [false, ''],
        phone_number: [false, ''],
        whatsapp_prefix: [false, ''],
        whatsapp_number: [false, ''],
        person_code: [false, ''],
        domicile: [false, ''],
        course: [false, ''],
        document_type: [false, ''],
        document_number: [false, ''],
        document_expiration: [false, ''],
        matricola_number: [false, ''],
        matricola_expiration: [false, ''],
        is_esner: [false, '']
    };

    const [formErrors, setFormErrors] = React.useState(initialFormErrors);

    const validateForm = () => {
        let valid = true;
        const newErrors = {...formErrors};
        const newCheckboxErrors = {...checkboxErrors};

        // Required fields
        const requiredFields = [
            'email', 'email_confirm', 'name', 'surname', 'birthdate', 'country', 'phone_prefix',
            'phone_number', 'person_code', 'domicile', 'course', 'document_type',
            'document_number', 'document_expiration', 'matricola_number', 'matricola_expiration'
        ];
        requiredFields.forEach(field => {
            if (!formData[field] || (typeof formData[field] === 'string' && formData[field].trim() === '')) {
                newErrors[field] = [true, 'This field is required'];
                valid = false;
            } else {
                newErrors[field] = [false, ''];
            }
        });

        // Validate WhatsApp fields only when a separate number is provided
        if (sameWAasPhone) {
            newErrors.whatsapp_prefix = [false, ''];
            newErrors.whatsapp_number = [false, ''];
        } else {
            ['whatsapp_prefix', 'whatsapp_number'].forEach(field => {
                if (!formData[field] || (typeof formData[field] === 'string' && formData[field].trim() === '')) {
                    newErrors[field] = [true, 'This field is required'];
                    valid = false;
                } else {
                    newErrors[field] = [false, ''];
                }
            });
        }
        // Validate matricola (exactly 6 digits)
        const matricolaRegex = /^\d{6}$/;
        if (!matricolaRegex.test(formData.matricola_number)) {
            newErrors.matricola_number = [true, 'Matricola must be exactly 6 numeric digits'];
            valid = false;
        } else newErrors.matricola_number = [false, ''];

        // Validate person code (exactly 8 digits)
        const personCodeRegex = /^\d{8}$/;
        if (!personCodeRegex.test(formData.person_code)) {
            newErrors.person_code = [true, 'Person Code must be exactly 8 digits'];
            valid = false;
        } else newErrors.person_code = [false, ''];

        // Email format regex (simple version)
        const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
        if (formData.email && !emailRegex.test(formData.email)) {
            newErrors.email = [true, 'Invalid email format'];
            valid = false;
        }

        // Validate emails equality
        if (formData.email !== formData.email_confirm) {
            newErrors.email_confirm = [true, 'Emails do not match'];
            valid = false;
        } else newErrors.email_confirm = [false, ''];

        // Checkbox validation
        Object.entries(checkboxes).forEach(([key, value]) => {
            if (!value) {
                newCheckboxErrors[key] = true;
                valid = false;
            } else {
                newCheckboxErrors[key] = false;
            }
        });

        setFormErrors(newErrors);
        setCheckboxErrors(newCheckboxErrors);
        if (!valid) setStatusMessage({message: "Error in form submission, check the errors below", state: 'error'});
        return valid;
    };

    const scrollUp = () => {
        window.scrollTo({
            top: 0,
            behavior: 'smooth'
        });
        window.setTimeout(() => bannerRef.current?.focus(), 0);
    }

    const formatDateString = (date) => {
        return dayjs(date).format('YYYY-MM-DD');
    };

    const handleChange = (e) => {
        let { name, value } = e.target;
        // Preserve leading zeros and enforce length for codes
        if (name === 'person_code') {
            value = value.replace(/\D/g, '');
            if (value.length > 8) value = value.slice(0, 8);
        }
        if (name === 'matricola_number') {
            // Only accept numeric digits, max 6
            value = value.replace(/\D/g, '');
            if (value.length > 6) value = value.slice(0, 6);
        }
        setFormData({
            ...formData,
            [name]: value,
        });
        if (formErrors[name]) {
            setFormErrors({
                ...formErrors,
                [name]: [false, '']
            });
        }
    };

    const handleDateChange = (name, date) => {
        setFormData({
            ...formData,
            [name]: date,
        });
    };

    const handleCheckboxChange = (e) => {
        const {name, checked} = e.target;
        setCheckboxes({
            ...checkboxes,
            [name]: checked
        });
        // Reset checkbox error when checked
        if (checked) {
            setCheckboxErrors({
                ...checkboxErrors,
                [name]: false
            });
        }
    };

    const handleSameNumberChange = (e) => {
        setSameWAasPhone(e.target.checked);
        if (e.target.checked) {
            setFormData({
                ...formData,
                whatsapp_prefix: formData.phone_prefix,
                whatsapp_number: formData.phone_number
            });
            setFormErrors(prev => ({
                ...prev,
                whatsapp_prefix: [false, ''],
                whatsapp_number: [false, '']
        }));
        }
    };

    // Compute exchange end date based on academic anchor dates (Feb 15, Jul 15)
    const computeExchangeEndDate = (semesters, startingSemester) => {
        const s = Number(semesters);
        const now = dayjs();

        // Autumn semester: Sep-Jan (ends Feb 15)
        // Spring semester: Feb-Jul (ends Jul 15)
        const isAutumn = startingSemester === 'autumn';
        
        // Build anchor dates alternating Feb/Jul for the next 3 years
        const anchors = [];
        for (let y = now.year(); y <= now.year() + 3; y++) {
            anchors.push(dayjs(`${y}-02-15`));
            anchors.push(dayjs(`${y}-07-15`));
        }

        // Filter only future anchors
        const futureAnchors = anchors.filter(d => d.isAfter(now));
        
        // Find the starting anchor based on semester type
        let startIndex = -1;
        for (let i = 0; i < futureAnchors.length; i++) {
            const month = futureAnchors[i].month(); // 0-indexed: Jan=0, Feb=1, Jul=6
            if ((isAutumn && month === 1) || (!isAutumn && month === 6)) {
                startIndex = i;
                break;
            }
        }

        // Calculate target index: start + (semesters - 1)
        // Each semester alternates between Feb and Jul
        const targetIndex = startIndex + (s - 1);
        
        return futureAnchors[targetIndex] || futureAnchors.at(-1);
    };

    const handleSemestersChange = (_e, value) => {
        if (!value) return;
        const semesters = value === 'more' ? 4 : value; // 4 for backend; logic caps at 3
        const computed = computeExchangeEndDate(semesters, formData.starting_semester);
        setFormData(prev => ({
            ...prev,
            mobility_semesters: semesters,
            matricola_expiration: computed
        }));
        setFormErrors(prev => ({...prev, matricola_expiration: [false, '']}));
    };

    const handleStartingSemesterChange = (_e, value) => {
        if (!value) return;
        const computed = computeExchangeEndDate(formData.mobility_semesters, value);
        setFormData(prev => ({
            ...prev,
            starting_semester: value,
            matricola_expiration: computed
        }));
    };

    // Initialize computed date if not yet aligned
    React.useEffect(() => {
        setFormData(prev => ({
            ...prev,
            matricola_expiration: computeExchangeEndDate(prev.mobility_semesters || 1, prev.starting_semester)
        }));
    }, []);

    const handleSubmit = (e) => {
        e.preventDefault();
        const computedEnd = computeExchangeEndDate(formData.mobility_semesters, formData.starting_semester);
        if (!formData.matricola_expiration || !dayjs(formData.matricola_expiration).isSame(computedEnd, 'day')) {
            setFormData(prev => ({...prev, matricola_expiration: computedEnd}));
        }
        if (!validateForm()) {
            scrollUp();
            return;
        }
        setStatusMessage(null);
        setIsLoading(true);

        // Removed zero-to-empty sanitization: backend now handles zero placeholders
        let body = {
            ...formData,
            whatsapp_prefix: sameWAasPhone ? formData.phone_prefix : formData.whatsapp_prefix,
            whatsapp_number: sameWAasPhone ? formData.phone_number : formData.whatsapp_number,
            birthdate: formatDateString(formData.birthdate),
            document_expiration: formatDateString(formData.document_expiration),
            matricola_expiration: formatDateString(computedEnd),
        };

        void fetchCustom("POST", '/profile/initiate-creation/', {
            body,
            auth: false,
            onSuccess: () => {
                setFormErrors(initialFormErrors);
                setSubmitted(true);
            },
            onError: (responseOrError) => {
                void defaultErrorHandler(responseOrError, (msgObj) => {
                    setStatusMessage(msgObj);
                    if (msgObj.fieldErrors) {
                        const newErrors = {...formErrors};
                        Object.entries(msgObj.fieldErrors).forEach(([field, message]) => {
                            if (newErrors[field]) newErrors[field] = [true, Array.isArray(message) ? message.join(', ') : message];
                        });
                        setFormErrors(newErrors);
                    } else setFormErrors(initialFormErrors);
                    scrollUp();
                });
            },
            onFinally: () => setIsLoading(false)
        });
    }

    if (isSubmitted) {
        return (
            <Box component="main"
                 display="flex"
                 flexDirection="column"
                 alignItems="center"
                 justifyContent="center"
                 minHeight="100vh"
                 px={{xs: 2, sm: 4}}
                 py={4}
                 bgcolor="#fff">
                <CheckCircleOutlineIcon aria-hidden="true" style={{fontSize: 100, color: green[500]}}/>
                <Typography variant="h4" component="h1" align="center" gutterBottom>
                    Your response has been sent.
                </Typography>
                <Typography variant="subtitle1" align="center">
                    Check your inbox to verify your email (validity of link: 7 days).
                </Typography>
                <Typography variant="body2" align="center" sx={{mt: 2}}>
                    In case you do not receive an email, please check your spam folder or contact us on our channels.
                </Typography>
            </Box>
        );
    }

    return (
        <Box component="main" sx={{maxWidth: 800, margin: 'auto', mt: {xs: 3, sm: 5}, mb: 5, px: {xs: 2, sm: 4}}}>
        <Box component="form" noValidate onSubmit={handleSubmit}>
            <img
                src={logo}
                alt='ESN Polimi Logo'
                style={{
                    height: '20vh',
                    maxWidth: '100%',
                    objectFit: 'contain',
                    marginBottom: "4px",
                    display: 'block',
                    marginLeft: 'auto',
                    marginRight: 'auto'
                }}
            />
            <Typography variant="h4" component="h1" align="center" gutterBottom mb={{xs: 3, sm: 5}}>ESN Polimi Registration - International
                Student</Typography>

            {statusMessage && (<StatusBanner bannerRef={bannerRef} message={statusMessage.message} state={statusMessage.state}/>)}

            <Typography variant="h5" component="h2" align="center" gutterBottom sx={{my: 3}}>Personal Information</Typography>
            <Typography
                variant="caption"
                align="right"
                display="block"
                sx={{mb: 1, color: 'text.secondary'}}>
                * required field
            </Typography>
            <Grid container spacing={3}>
                <Grid size={{xs: 12, sm: 4}}>
                    <TextField
                        label="Name"
                        variant="outlined"
                        name="name"
                        autoComplete="given-name"
                        value={formData.name}
                        onChange={handleChange}
                        fullWidth
                        required
                        error={formErrors.name[0]}
                        helperText={formErrors.name[1]}/>
                </Grid>
                <Grid size={{xs: 12, sm: 4}}>
                    <TextField
                        label="Surname"
                        variant="outlined"
                        name="surname"
                        autoComplete="family-name"
                        value={formData.surname}
                        onChange={handleChange}
                        fullWidth
                        required
                        error={formErrors.surname[0]}
                        helperText={formErrors.surname[1]}/>
                </Grid>
                <Grid size={{xs: 12, sm: 4}}>
                    <LocalizationProvider dateAdapter={AdapterDayjs} adapterLocale='en-gb'>
                        <DatePicker
                            label="Birthdate *"
                            value={formData.birthdate}
                            onChange={(date) => handleDateChange('birthdate', date)}
                            maxDate={dayjs()}
                            slotProps={{
                                textField: {
                                    fullWidth: true,
                                    variant: 'outlined',
                                    error: formErrors.birthdate[0],
                                    helperText: formErrors.birthdate[1]
                                }
                            }}/>
                    </LocalizationProvider>
                </Grid>
                <Grid size={{xs: 12, sm: 6}}>
                    <TextField
                        label="Email"
                        variant="outlined"
                        name="email"
                        type="email"
                        autoComplete="email"
                        value={formData.email}
                        onChange={handleChange}
                        fullWidth
                        required
                        error={formErrors.email[0]}
                        helperText={formErrors.email[1]}/>
                </Grid>
                <Grid size={{xs: 12, sm: 6}}>
                    <TextField
                        label="Confirm Email"
                        variant="outlined"
                        name="email_confirm"
                        type="email"
                        autoComplete="email"
                        value={formData.email_confirm}
                        onChange={handleChange}
                        fullWidth
                        required
                        error={formErrors.email_confirm[0]}
                        helperText={formErrors.email_confirm[1]}/>
                    <Box sx={{mt: 1}} aria-live="polite">
                        {formData.email_confirm && (
                            <Typography variant="caption" sx={{
                                display: 'flex',
                                alignItems: 'center',
                                color: formData.email === formData.email_confirm ? 'success.main' : 'text.secondary'
                            }}>
                                {formData.email === formData.email_confirm
                                    ? <CheckIcon aria-hidden="true" fontSize="small" sx={{mr: 0.5}}/>
                                    : <CloseIcon aria-hidden="true" fontSize="small" sx={{mr: 0.5}}/>
                                }
                                {formData.email === formData.email_confirm
                                    ? "The emails match"
                                    : "The emails do not match"}
                            </Typography>
                        )}
                    </Box>
                </Grid>
                <Grid size={{xs: 12, sm: 6}}>
                    <FormControl fullWidth required error={formErrors.country[0]}>
                        <InputLabel id="country-label">Nationality</InputLabel>
                        <Select
                            variant="outlined"
                            labelId="country-label"
                            name="country"
                            value={formData.country}
                            onChange={handleChange}
                            label="Nationality">
                            {countryCodes.map((country) => (
                                <MenuItem key={country.code} value={country.code}>
                                    {country.name}
                                </MenuItem>
                            ))}
                        </Select>
                        {formErrors.country[0] && <FormHelperText>{formErrors.country[1]}</FormHelperText>}
                    </FormControl>
                </Grid>
                <Grid size={{xs: 12, sm: 6}}>
                    <TextField
                        label="Home Domicile Address"
                        variant="outlined"
                        name="domicile"
                        autoComplete="street-address"
                        value={formData.domicile}
                        onChange={handleChange}
                        fullWidth
                        required
                        error={formErrors.domicile[0]}
                        helperText={formErrors.domicile[1]}/>
                </Grid>
                <Grid size={{xs: 4, sm: 2}}>
                    <FormControl fullWidth required error={formErrors.phone_prefix[0]}>
                        <InputLabel id="phone-prefix-label">Prefix</InputLabel>
                        <Select
                            variant="outlined"
                            labelId="phone-prefix-label"
                            id="phone-prefix"
                            name="phone_prefix"
                            value={formData.phone_prefix}
                            onChange={handleChange}
                            label="Prefix"
                            required
                            renderValue={(value) => value}>
                            {countryCodes.map((country) => (
                                <MenuItem key={country.code} value={country.dial}>
                                    {country.dial} ({country.name})
                                </MenuItem>
                            ))}
                        </Select>
                        {formErrors.phone_prefix[0] && <FormHelperText>{formErrors.phone_prefix[1]}</FormHelperText>}
                    </FormControl>
                </Grid>
                <Grid size={{xs: 8, sm: 4}}>
                    <TextField
                        label="Phone Number"
                        variant="outlined"
                        name="phone_number"
                        type="tel"
                        inputMode="tel"
                        autoComplete="tel-national"
                        value={formData.phone_number}
                        onChange={handleChange}
                        fullWidth
                        required
                        error={formErrors.phone_number[0]}
                        helperText={formErrors.phone_number[1]}/>
                </Grid>
                <Grid size={{xs: 12, sm: 6}}>
                    <FormControlLabel
                        control={
                            <Checkbox
                                checked={sameWAasPhone}
                                onChange={handleSameNumberChange}
                                name="sameAsPhone"
                                color="primary"/>
                        }
                        label="Same number for WhatsApp"
                    />
                </Grid>
                {!sameWAasPhone && (<>
                    <Grid size={{xs: 4, sm: 2}}>
                        <FormControl fullWidth required error={formErrors.whatsapp_prefix[0]}>
                            <InputLabel id="whatsapp-prefix-label">Prefix</InputLabel>
                            <Select
                                variant="outlined"
                                labelId="whatsapp-prefix-label"
                                id="whatsapp-prefix"
                                name="whatsapp_prefix"
                                value={formData.whatsapp_prefix}
                                onChange={handleChange}
                                label="Prefix"
                                required
                                renderValue={(value) => value}>
                                {countryCodes.map((country) => (
                                    <MenuItem key={country.code} value={country.dial}>
                                        {country.dial} ({country.name})
                                    </MenuItem>
                                ))}
                            </Select>
                            {formErrors.whatsapp_prefix[0] && <FormHelperText>{formErrors.whatsapp_prefix[1]}</FormHelperText>}
                        </FormControl>
                    </Grid>
                    <Grid size={{xs: 8, sm: 4}}>
                        <TextField
                            label="Whatsapp Number"
                            variant="outlined"
                            name="whatsapp_number"
                            type="tel"
                            inputMode="tel"
                            autoComplete="tel-national"
                            value={formData.whatsapp_number}
                            onChange={handleChange}
                            fullWidth
                            required
                            error={formErrors.whatsapp_number[0]}
                            helperText={formErrors.whatsapp_number[1]}/>
                    </Grid>
                </>)}
            </Grid>

            <Typography variant="h5" component="h2" align="center" gutterBottom my={4}>Document Information</Typography>
            <Grid container spacing={3}>
                <Grid size={{xs: 12, sm: 4}}>
                    <FormControl fullWidth required error={formErrors.document_type[0]}>
                        <InputLabel id="document-type-label">Type</InputLabel>
                        <Select
                            variant="outlined"
                            labelId="document-type-label"
                            name="document_type"
                            value={formData.document_type}
                            onChange={handleChange}
                            label="Type"
                            required>
                            <MenuItem value="Passport">Passport</MenuItem>
                            <MenuItem value="ID Card">ID Card</MenuItem>
                            <MenuItem value="Driving License">Driving License</MenuItem>
                            <MenuItem value="Residency Permit">Residency Permit</MenuItem>
                            <MenuItem value="Other">Other</MenuItem>
                        </Select>
                        {formErrors.document_type[0] && <FormHelperText>{formErrors.document_type[1]}</FormHelperText>}
                    </FormControl>
                </Grid>
                <Grid size={{xs: 12, sm: 4}}>
                    <TextField
                        label="Number"
                        variant="outlined"
                        name="document_number"
                        value={formData.document_number}
                        onChange={handleChange}
                        fullWidth
                        required
                        error={formErrors.document_number[0]}
                        helperText={formErrors.document_number[1]}/>
                </Grid>
                <Grid size={{xs: 12, sm: 4}}>
                    <LocalizationProvider dateAdapter={AdapterDayjs} adapterLocale='en-gb'>
                        <DatePicker
                            label="Expiration Date *"
                            value={formData.document_expiration}
                            onChange={(date) => handleDateChange('document_expiration', date)}
                            slotProps={{
                                textField: {
                                    fullWidth: true,
                                    variant: 'outlined',
                                    error: formErrors.document_expiration[0],
                                    helperText: formErrors.document_expiration[1]
                                }
                            }}/>
                    </LocalizationProvider>
                </Grid>
            </Grid>

            <Typography variant="h5" component="h2" align="center" gutterBottom my={4}>Exchange Information</Typography>
            <Grid container spacing={3}>
                <Grid size={{xs: 12}}>
                    <FormControl fullWidth required error={formErrors.course[0]}>
                        <InputLabel id="course-label">Field of Study</InputLabel>
                        <Select
                            variant="outlined"
                            labelId="course-label"
                            name="course"
                            value={formData.course}
                            onChange={handleChange}
                            label="Field of Study">
                            <MenuItem value="Engineering">Engineering</MenuItem>
                            <MenuItem value="Design">Design</MenuItem>
                            <MenuItem value="Architecture">Architecture</MenuItem>
                        </Select>
                        {formErrors.course[0] && <FormHelperText>{formErrors.course[1]}</FormHelperText>}
                    </FormControl>
                </Grid>
                
                {/* Starting Semester selector */}
                <Grid size={{xs: 12, sm: 6}} sx={{display: 'flex', alignItems: 'center', justifyContent: 'center'}}>
                    <FormControl component="fieldset"
                                 sx={{width: '100%', display: 'flex', flexDirection: 'column', alignItems: 'center'}}>
                        <FormLabel
                            id="starting-semester-label"
                            component="legend"
                            sx={{
                                fontSize: '0.75rem',
                                fontWeight: 600,
                                textTransform: 'uppercase',
                                color: 'text.secondary',
                                mb: 0.5,
                                textAlign: 'center',
                                width: '100%'
                            }}>
                            Starting Semester *
                        </FormLabel>
                        <ToggleButtonGroup
                            exclusive
                            size="small"
                            value={formData.starting_semester}
                            onChange={handleStartingSemesterChange}
                            aria-labelledby="starting-semester-label"
                            sx={{
                                display: 'flex',
                                flexWrap: 'wrap',
                                justifyContent: 'center',
                                width: '100%',
                                '& .MuiToggleButton-root': {
                                    flex: {xs: '1 1 auto', sm: 'initial'},
                                    px: {xs: 1, sm: 2},
                                    py: 0.6,
                                    fontSize: {xs: '0.75rem', sm: '0.8rem'}
                                }
                            }}>
                            <ToggleButton value="autumn">Autumn (Sep-Jan)</ToggleButton>
                            <ToggleButton value="spring">Spring (Feb-Jul)</ToggleButton>
                        </ToggleButtonGroup>
                    </FormControl>
                </Grid>
                
                {/* Number of semesters selector */}
                <Grid size={{xs: 12, sm: 6}} sx={{display: 'flex', alignItems: 'center', justifyContent: 'center'}}>
                    <FormControl component="fieldset"
                                 sx={{width: '100%', display: 'flex', flexDirection: 'column', alignItems: 'center'}}>
                        <FormLabel
                            id="mobility-semesters-label"
                            component="legend"
                            sx={{
                                fontSize: '0.75rem',
                                fontWeight: 600,
                                letterSpacing: '0.5px',
                                textTransform: 'uppercase',
                                color: 'text.secondary',
                                mb: 0.5,
                                textAlign: 'center',
                                width: '100%'
                            }}>
                            Semesters of Mobility (including the current) *
                        </FormLabel>
                        <ToggleButtonGroup
                            exclusive
                            size="small"
                            value={formData.mobility_semesters >= 4 ? 'more' : formData.mobility_semesters}
                            onChange={handleSemestersChange}
                            aria-labelledby="mobility-semesters-label"
                            sx={{
                                display: 'flex',
                                justifyContent: 'center',
                                width: '100%',
                                '& .MuiToggleButton-root': {
                                    px: 2,
                                    py: 0.6,
                                    fontSize: '0.8rem'
                                }
                            }}>
                            <ToggleButton value={1}>1</ToggleButton>
                            <ToggleButton value={2}>2</ToggleButton>
                            <ToggleButton value="more">3+</ToggleButton>
                        </ToggleButtonGroup>
                    </FormControl>
                </Grid>
                <Grid size={{xs: 12, sm: 6}}>
                    <TextField
                        label="Person Code (8 digits)"
                        variant="outlined"
                        name="person_code"
                        type="text"
                        inputMode="numeric"
                        value={formData.person_code}
                        onChange={handleChange}
                        fullWidth
                        required
                        error={formErrors.person_code[0]}
                        helperText={formErrors.person_code[1]}/>
                </Grid>
                <Grid size={{xs: 12, sm: 6}}>
                    <TextField
                        label="Matricola (6 digits)"
                        variant="outlined"
                        name="matricola_number"
                        type="text"
                        inputMode="numeric"
                        value={formData.matricola_number}
                        onChange={handleChange}
                        fullWidth
                        required
                        error={formErrors.matricola_number[0]}
                        helperText={formErrors.matricola_number[1]}/>
                </Grid>
                <Grid size={{xs: 12}}>
                    <Typography variant="body2" color="text.secondary" sx={{mb: 2}}>
                        You can find your Person Code and Matricola in the Polimi App under your profile section, or
                        from the Online Services.
                        <br/> In case the university has not provided you a Person Code or Matricola yet, you can fill the field with 8 or 6
                        0s.
                        <br/>
                        <br/> <strong>Note:</strong> If your matricola has a different format (e.g., 1 letter + 5 digits), please contact the secretariat at <a href="mailto:info@esnpolimi.it">info@esnpolimi.it</a>
                    </Typography>
                </Grid>
            </Grid>

            <Grid container spacing={3} mt={3}>
                <Grid size={{xs: 12}}>
                    <FormControlLabel
                        control={
                            <Checkbox
                                name="acceptStatute"
                                checked={checkboxes.acceptStatute}
                                onChange={handleCheckboxChange}
                                required
                                slotProps={{input: {'aria-invalid': checkboxErrors.acceptStatute}}}
                                sx={{
                                    color: checkboxErrors.acceptStatute ? 'error.main' : undefined,
                                    '&.Mui-checked': {color: checkboxErrors.acceptStatute ? 'error.main' : undefined}
                                }}/>
                        }
                        label={
                            <span>
                                I declare that I have read and accepted the{' '}
                                <Link href={links.statute} target="_blank" rel="noopener noreferrer" underline="always">
                                    ESN Politecnico Milano Charter
                                </Link>
                            </span>
                        }/>
                    {checkboxErrors.acceptStatute && <FormHelperText error sx={{ml: 4}}>This declaration is required</FormHelperText>}
                </Grid>
                <Grid size={{xs: 12}}>
                    <FormControlLabel
                        control={
                            <Checkbox
                                name="acceptPurposes"
                                checked={checkboxes.acceptPurposes}
                                onChange={handleCheckboxChange}
                                required
                                slotProps={{input: {'aria-invalid': checkboxErrors.acceptPurposes}}}
                                sx={{
                                    color: checkboxErrors.acceptPurposes ? 'error.main' : undefined,
                                    '&.Mui-checked': {color: checkboxErrors.acceptPurposes ? 'error.main' : undefined}
                                }}/>
                        }
                        label="I declare that I fully share the aims of the Association (ref. Article 2 of the Charter)"
                    />
                    {checkboxErrors.acceptPurposes && <FormHelperText error sx={{ml: 4}}>This declaration is required</FormHelperText>}
                </Grid>
                <Grid size={{xs: 12}}>
                    <FormControlLabel
                        control={
                            <Checkbox
                                name="acceptRegulation"
                                checked={checkboxes.acceptRegulation}
                                onChange={handleCheckboxChange}
                                required
                                slotProps={{input: {'aria-invalid': checkboxErrors.acceptRegulation}}}
                                sx={{
                                    color: checkboxErrors.acceptRegulation ? 'error.main' : undefined,
                                    '&.Mui-checked': {color: checkboxErrors.acceptRegulation ? 'error.main' : undefined}
                                }}/>
                        }
                        label={
                            <span>
                                I declare that I accept all the terms stated in the{' '}
                                <Link href={links.regulation} target="_blank" rel="noopener noreferrer"
                                      underline="always">
                                    Internal Rules
                                </Link>
                                {' '}and all subsequent changes and additions
                            </span>
                        }/>
                    {checkboxErrors.acceptRegulation && <FormHelperText error sx={{ml: 4}}>This declaration is required</FormHelperText>}
                </Grid>
                <Grid size={{xs: 12}}>
                    <FormControlLabel
                        control={
                            <Checkbox
                                name="acceptPrivacy"
                                checked={checkboxes.acceptPrivacy}
                                onChange={handleCheckboxChange}
                                required
                                slotProps={{input: {'aria-invalid': checkboxErrors.acceptPrivacy}}}
                                sx={{
                                    color: checkboxErrors.acceptPrivacy ? 'error.main' : undefined,
                                    '&.Mui-checked': {color: checkboxErrors.acceptPrivacy ? 'error.main' : undefined}
                                }}/>
                        }
                        label={
                            <span>
                                I declare that I have read the attached{' '}
                                <Link href={links.privacy} target="_blank" rel="noopener noreferrer" underline="always">
                                    Privacy Disclaimer
                                </Link>
                                {' '}and that I agree to the usage of my personal data according to the Regulation EU 2016/679 (GDPR) and to be aware of my guaranteed rights by the afore-mentioned law
                            </span>
                        }/>
                    {checkboxErrors.acceptPrivacy && <FormHelperText error sx={{ml: 4}}>This declaration is required</FormHelperText>}
                </Grid>
            </Grid>

            <Button type="submit"
                    variant="contained"
                    color="primary"
                    fullWidth
                    sx={{mt: 4}}
                    startIcon={!isLoading && <LoginIcon/>}
                    disabled={isLoading}>
                {isLoading ? <CircularProgress size={24} color="inherit"/> : "Submit"}
            </Button>
        </Box>
        </Box>
    );
}
