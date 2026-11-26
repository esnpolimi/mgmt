// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2025-2026 Erasmus Student Network - Politecnico di Milano

import {useEffect} from 'react';
import {BrowserRouter as Router, Routes, Route, useLocation} from 'react-router-dom';
import './App.css';
import {AuthProvider, useAuth} from "./Context/AuthContext.jsx";
import {SidebarProvider} from './Context/SidebarContext.jsx';
import useMaintenanceNotification from './utils/useMaintenanceNotification.js';
import MaintenanceBanner from './Components/MaintenanceBanner.jsx';
import Login from './Pages/Login.jsx'
import ErasmusForm from './Pages/ErasmusForm.jsx';
import ESNerForm from './Pages/ESNerForm.jsx';
import ErasmusProfiles from './Pages/profiles/ErasmusProfiles.jsx';
import ESNersProfiles from './Pages/profiles/ESNersProfiles.jsx';
import Home from './Pages/Home.jsx'
import TreasuryDashboard from './Pages/treasury/TreasuryDashboard.jsx';
import AccountsList from './Pages/treasury/AccountsList.jsx';
import EventsList from './Pages/events/EventsList.jsx';
import Event from './Pages/events/Event.jsx';
import EventFormLogin from './Pages/events/EventFormLogin.jsx';
import EventForm from './Pages/events/EventForm.jsx';
import EventFormResult from './Pages/events/EventFormResult.jsx';
import EventPayment from './Pages/events/EventPayment.jsx';
import EventWhatsApp from './Pages/events/EventWhatsApp.jsx';
import ProtectedRoute from "./Components/ProtectedRoute.jsx";
import EmailVerification from './Pages/EmailVerification.jsx';
import ResetPassword from "./Pages/ResetPassword.jsx";
import TransactionsList from "./Pages/treasury/TransactionsList.jsx";
import ReimbursementRequestsList from "./Pages/treasury/ReimbursementRequestsList.jsx";
import Profile from "./Pages/profiles/Profile.jsx";
import UrlSanitizer from "./UrlSanitizer";
import ContentManager from "./Pages/ContentManager.jsx";
import WhatsAppForm from "./Pages/WhatsAppForm.jsx";
import Wishlist from "./Pages/Wishlist.jsx";
import WishlistSubmissions from "./Pages/WishlistSubmissions.jsx";

const ROUTE_META = [
    {pattern: /^\/erasmus_form\/?$/, title: 'International Student Registration - ESN Polimi', lang: 'en'},
    {pattern: /^\/whatsapp\/?$/, title: 'WhatsApp Group Admission - ESN Polimi', lang: 'en'},
    {pattern: /^\/wishlist\/?$/, title: 'ESN Wishlist - ESN Polimi', lang: 'en'},
    {pattern: /^\/verify-email\//, title: 'Email Verification - ESN Polimi', lang: 'en'},
    {pattern: /^\/event\/[^/]+\/formlogin\/?$/, title: 'Event Registration Login - ESN Polimi', lang: 'en'},
    {pattern: /^\/event\/[^/]+\/form\/?$/, title: 'Event Registration Form - ESN Polimi', lang: 'en'},
    {pattern: /^\/event\/[^/]+\/formresult\/?$/, title: 'Event Subscription Result - ESN Polimi', lang: 'en'},
    {pattern: /^\/event\/[^/]+\/pay\/?$/, title: 'Event Payment - ESN Polimi', lang: 'en'},
    {pattern: /^\/event\/[^/]+\/whatsapp\/?$/, title: 'Event WhatsApp Group - ESN Polimi', lang: 'en'},
    {pattern: /^\/esner_form\/?$/, title: 'Registrazione ESNer - ESN Polimi', lang: 'it'},
    {pattern: /^\/reset-password\//, title: 'Reimposta Password - ESN Polimi', lang: 'it'},
    {pattern: /^\/login\/?$/, title: 'Login - ESN Polimi Management', lang: 'it'},
    {pattern: /^\/$/, title: 'Home - ESN Polimi Management', lang: 'it'},
    {pattern: /^\/profiles\/erasmus\/?$/, title: 'Profili Erasmus - ESN Polimi Management', lang: 'it'},
    {pattern: /^\/profiles\/esners\/?$/, title: 'Profili ESNers - ESN Polimi Management', lang: 'it'},
    {pattern: /^\/profile\//, title: 'Dettaglio Profilo - ESN Polimi Management', lang: 'it'},
    {pattern: /^\/events\/?$/, title: 'Lista Eventi - ESN Polimi Management', lang: 'it'},
    {pattern: /^\/event\//, title: 'Dettaglio Evento - ESN Polimi Management', lang: 'it'},
    {pattern: /^\/treasury\/accounts_list\/?$/, title: 'Lista Casse - ESN Polimi Management', lang: 'it'},
    {pattern: /^\/treasury\/transactions_list/, title: 'Lista Transazioni - ESN Polimi Management', lang: 'it'},
    {pattern: /^\/treasury\/reimbursement_requests_list\/?$/, title: 'Richieste Rimborso - ESN Polimi Management', lang: 'it'},
    {pattern: /^\/treasury\/?$/, title: 'Dashboard Tesoreria - ESN Polimi Management', lang: 'it'},
    {pattern: /^\/content-manager\/?$/, title: 'Gestione Contenuti - ESN Polimi Management', lang: 'it'},
    {pattern: /^\/wishlist-submissions\/?$/, title: 'Wishlist Submissions - ESN Polimi Management', lang: 'it'},
];

function getRouteMeta(pathname) {
    return ROUTE_META.find((r) => r.pattern.test(pathname)) || {
        title: 'ESN Polimi Management System',
        lang: 'en',
    };
}

function RouteAccessibility() {
    const {pathname} = useLocation();
    const meta = getRouteMeta(pathname);

    useEffect(() => {
        document.title = meta.title;
        document.documentElement.lang = meta.lang;
    }, [meta.title, meta.lang]);

    return (
        <>
            <a href="#main-content" className="skip-link">
                {meta.lang === 'en' ? 'Skip to main content' : 'Vai al contenuto principale'}
            </a>
            <div className="sr-only" aria-live="polite" aria-atomic="true">
                {meta.title}
            </div>
        </>
    );
}

/**
 * Inner shell rendered inside AuthProvider so that useMaintenanceNotification
 * can receive the current access token and recreate the SSE connection after
 * each token rotation without needing to read directly from localStorage.
 */
function AppShell() {
    const {accessToken} = useAuth();
    const {notification, dismiss} = useMaintenanceNotification(accessToken);

    return (
        <>
            <Router>
                <UrlSanitizer />
                <RouteAccessibility />
                <div id="main-content" tabIndex={-1} style={{outline: 'none'}}>
                <Routes>
                    <Route path="/verify-email/:uid/:token" element={<EmailVerification/>}/>
                    <Route path="/reset-password/:uid/:token" element={<ResetPassword/>}/>
                    <Route path='/login' element={<Login/>}/>
                    <Route path='/' element={<ProtectedRoute><Home/></ProtectedRoute>}/>
                    <Route path='/profiles/erasmus' element={<ProtectedRoute><ErasmusProfiles/></ProtectedRoute>}/>
                    <Route path='/profiles/esners' element={<ProtectedRoute><ESNersProfiles/></ProtectedRoute>}/>
                    <Route path='/profile/:id' element={<ProtectedRoute><Profile/></ProtectedRoute>}/>
                    <Route path='/erasmus_form' element={<ErasmusForm/>}/>
                    <Route path='/esner_form' element={<ESNerForm/>}/>
                    <Route path='/whatsapp' element={<WhatsAppForm/>}/>
                    <Route path='/wishlist' element={<Wishlist/>}/>
                    <Route path='/wishlist-submissions' element={<ProtectedRoute requiredGroup="Board"><WishlistSubmissions/></ProtectedRoute>}/>
                    <Route path='/events' element={<ProtectedRoute><EventsList/></ProtectedRoute>}/>
                    <Route path='/event/:id' element={<ProtectedRoute><Event/></ProtectedRoute>}/>
                    <Route path='/event/:id/formlogin' element={<EventFormLogin/>}/>
                    <Route path='/event/:id/form' element={<EventForm/>}/>
                    <Route path='/event/:id/formresult' element={<EventFormResult/>}/>
                    <Route path='/event/:id/pay' element={<EventPayment/>}/>
                    <Route path='/event/:id/whatsapp' element={<EventWhatsApp/>}/>
                    <Route path='/treasury' element={<ProtectedRoute requiredPermission="change_account"><TreasuryDashboard/></ProtectedRoute>}/>
                    <Route path='/treasury/accounts_list' element={<ProtectedRoute requiredPermission="change_account"><AccountsList/></ProtectedRoute>}/>
                    <Route path='/treasury/transactions_list' element={<ProtectedRoute requiredPermission="change_account"><TransactionsList/></ProtectedRoute>}/>
                    <Route path='/treasury/transactions_list/:id' element={<ProtectedRoute requiredPermission="change_account"><TransactionsList/></ProtectedRoute>}/>
                    <Route path='/treasury/reimbursement_requests_list' element={<ProtectedRoute><ReimbursementRequestsList/></ProtectedRoute>}/>
                    <Route path='/content-manager' element={<ProtectedRoute requiredPermission="manage_content"><ContentManager/></ProtectedRoute>}/>
                </Routes>
                </div>
            </Router>
            {notification && (
                <MaintenanceBanner message={notification.message} onClose={dismiss}/>
            )}
        </>
    );
}

function App() {
    return (
        <AuthProvider>
            <SidebarProvider>
                <AppShell />
            </SidebarProvider>
        </AuthProvider>
    );
}

export default App;
