import {createContext, useCallback, useContext, useEffect, useState, useRef} from "react";
import {fetchCustom, defaultErrorHandler} from "../api/api";
import {jwtDecode} from "jwt-decode";
import * as Sentry from "@sentry/react";

const AuthContext = createContext(null);

function decodeAccessToken(token) {
    if (typeof token !== 'string' || !/^[\w-]+\.[\w-]+\.[\w-]+$/.test(token)) {
        throw new Error('Formato del token di sessione non valido.');
    }
    const claims = jwtDecode(token);
    if (claims?.token_type !== 'access' || !Number.isFinite(claims.exp) || claims.exp <= Date.now() / 1000) {
        throw new Error('Token di sessione non valido o scaduto.');
    }
    return claims;
}

function getSessionUser(accessToken) {
    const {user, user_id: email} = decodeAccessToken(accessToken);
    if (typeof email !== 'string' || user?.profile?.email !== email ||
        !Array.isArray(user.groups) || !user.groups.every(group => typeof group === 'string') ||
        !Array.isArray(user.permissions) || !user.permissions.every(permission => typeof permission === 'string')) {
        throw new Error('Identità del token di sessione non valida.');
    }
    return user;
}

export const AuthProvider = ({children}) => {
    const refreshTimer = useRef(null);
    const [accessToken, setAccessToken] = useState(null);
    const [user, setUser] = useState(null);
    const [loading, setLoading] = useState(true);

    useEffect(() => { // tag every frontend Sentry event with the user, searchable by email
        const email = user?.profile?.email;
        Sentry.setUser(email ? {id: email, email} : null);
    }, [user]);

    const login = (email, password) => {
        return new Promise((resolve) => {
            void fetchCustom("POST", "/login/", {
                body: {email, password},
                auth: false,
                onSuccess: (results) => {
                    const user = getSessionUser(results.access);
                    localStorage.setItem("accessToken", results.access);
                    setAccessToken(results.access);
                    setUser(user);
                    console.log("Login successful");
                    resolve(true);
                },
                onError: (responseOrError) => defaultErrorHandler(responseOrError, (msgObj) => resolve(msgObj.message)),
            });
        });
    };

    const logout = useCallback(({skipApiCall = false} = {}) => {
        console.log("Logout function called");

        if (refreshTimer.current) {
            console.log("Aborting refresh timer...");
            clearTimeout(refreshTimer.current);
            refreshTimer.current = null;
        }

        if (!skipApiCall) {
            void fetchCustom("POST", "/logout/", {
                auth: false,
                onError: error => defaultErrorHandler(error, ({message}) => console.error("Logout failed", message)),
            });
        }
        localStorage.removeItem("accessToken");
        localStorage.removeItem("refreshToken");
        localStorage.removeItem("user");
        setAccessToken(null);
        setUser(null);
        console.log("Logged out successfully");
    }, []);


    const refreshAccessToken = useCallback(() => {
        if (accessToken) {
            void fetchCustom("POST", "/api/token/refresh/", {
                auth: false,
                onSuccess: (results) => {
                    if (localStorage.getItem("accessToken") !== accessToken) return;
                    const user = getSessionUser(results.access);
                    localStorage.setItem("accessToken", results.access);
                    setAccessToken(results.access);
                    setUser(user);
                },
                onError: (error) => {
                    if (localStorage.getItem("accessToken") !== accessToken) return;
                    if (error instanceof Error) Sentry.captureException(error);
                    clearTimeout(refreshTimer.current);
                    const expiresIn = jwtDecode(accessToken).exp * 1000 - Date.now();
                    refreshTimer.current = setTimeout(() => {
                        if (localStorage.getItem("accessToken") === accessToken) logout({skipApiCall: true});
                    }, Math.max(0, expiresIn));
                }
            });
        }
    }, [accessToken, logout]);


    useEffect(() => {
        const clearRefreshTimer = () => {
            if (refreshTimer.current) {
                clearTimeout(refreshTimer.current);
                refreshTimer.current = null;
            }
        };

        if (!accessToken) {
            console.log("No access token found, skipping refresh scheduling");
            return;
        }

        const {exp} = jwtDecode(accessToken);
        const refreshTime = Math.max(0, (exp - 30) * 1000 - Date.now());

        clearRefreshTimer();

        refreshTimer.current = setTimeout(refreshAccessToken, refreshTime);
        return clearRefreshTimer;
    }, [accessToken, refreshAccessToken]);

    useEffect(() => {
        const initializeAuth = () => {
            const storedToken = localStorage.getItem("accessToken");
            localStorage.removeItem("refreshToken");
            localStorage.removeItem("user");

            if (storedToken) {
                try {
                    const user = getSessionUser(storedToken);
                    setAccessToken(storedToken);
                    setUser(user);
                } catch (e) {
                    Sentry.captureException(e);
                    console.error("Token decode error", e);
                    logout({skipApiCall: true}); // invalid token
                }
            }

            setLoading(false);
        };
        initializeAuth();
    }, [logout]);

    return (
        <AuthContext.Provider value={{user, accessToken, refreshAccessToken, logout, login, loading}}>
            {children}
        </AuthContext.Provider>
    );
};

export const useAuth = () => useContext(AuthContext);
