import {useEffect, useRef, useState} from 'react';
import ContentCopyIcon from '@mui/icons-material/ContentCopy';
import {createPortal} from 'react-dom';

const popupStyle = {
    display: 'flex',
    alignItems: 'center',
    position: 'fixed',
    right: '16px',
    top: '16px',
    backgroundColor: '#d32f2f',
    color: 'white',
    padding: '12px 15px',
    borderRadius: '6px',
    cursor: 'pointer',
    zIndex: 10000,
    boxShadow: '0 4px 12px rgba(0,0,0,0.15)',
    minWidth: 'min(250px, calc(100vw - 32px))',
    maxWidth: 'min(350px, calc(100vw - 32px))',
    fontWeight: 500,
    fontSize: '14px',
    opacity: 0,
};

const successColor = '#2e7d32';

const Popup = ({message, state, duration = 4000}) => {
    const [visible, setVisible] = useState(false);
    const timerRef = useRef();
    const remainingRef = useRef(duration);
    const startTimeRef = useRef();

    useEffect(() => {
        if (!message) return;
        setVisible(true);
        startTimeRef.current = Date.now();
        timerRef.current = setTimeout(() => setVisible(false), duration);
        remainingRef.current = duration;
        return () => clearTimeout(timerRef.current);
    }, [message, state, duration]);

    const handleMouseEnter = () => {
        if (timerRef.current) {
            clearTimeout(timerRef.current);
            timerRef.current = null;
            // Calculate remaining time
            const elapsed = Date.now() - startTimeRef.current;
            remainingRef.current = Math.max(duration - elapsed, 0);
        }
    };

    const handleMouseLeave = () => {
        if (!visible || timerRef.current) return;
        startTimeRef.current = Date.now();
        timerRef.current = setTimeout(() => setVisible(false), remainingRef.current);
    };

    if (!message) return null;

    const popupContent = (
        <div
            style={{
                ...popupStyle,
                backgroundColor: state === 'success' ? successColor : popupStyle.backgroundColor,
                opacity: visible ? 1 : 0,
                transition: visible ? 'none' : 'opacity 2s ease-out',
                pointerEvents: 'none',
            }}
            role="alert"
            onMouseEnter={handleMouseEnter}
            onMouseLeave={handleMouseLeave}>
            {state === 'error' && (
                <button style={{
                    marginRight: '10px',
                    cursor: 'pointer',
                    border: 'none',
                    color: 'white',
                    backgroundColor: 'transparent',
                    padding: 0,
                    pointerEvents: 'auto',
                }}
                        onClick={() => navigator.clipboard.writeText(message)}
                        aria-label="Copy error">
                    <ContentCopyIcon/>
                </button>
            )}
            <span style={{wordBreak: 'break-word', overflowWrap: 'anywhere'}}>{message}</span>
        </div>
    );

    // Use portal to render at the top level of the DOM
    return createPortal(popupContent, document.body);
};


export default Popup;