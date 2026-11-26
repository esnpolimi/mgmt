import React, {useRef} from 'react';
import {Button, Typography, Box} from '@mui/material';
import UploadFileIcon from '@mui/icons-material/UploadFile';

export default function ReceiptFileUpload({
    file,
    onFileChange,
    label = "Carica file",
    removable = true,
    helperText,
    accept = "application/pdf,image/*",
    dense = false
}) {
    const inputRef = useRef(null);
    const handleChange = (e) => {
        const f = e.target.files && e.target.files[0] ? e.target.files[0] : null;
        onFileChange(f);
    };
    const handleKeyDown = (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            inputRef.current?.click();
        }
    };
    return (
        <Box sx={{mb: 1.5}}>
            <Button
                size={dense ? "small" : "medium"}
                startIcon={<UploadFileIcon sx={{flexShrink: 0}}/>}
                variant={file ? "outlined" : "contained"}
                component="label"
                onKeyDown={handleKeyDown}
                fullWidth
                sx={{
                    mt: 1,
                    mb: 1,
                    justifyContent: 'flex-start',
                    textTransform: 'none',
                    overflow: 'hidden'
                }}>
                <Box component="span" sx={{overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', minWidth: 0}}>
                    {file ? `File: ${file.name}` : label}
                </Box>
                <input
                    ref={inputRef}
                    type="file"
                    hidden
                    accept={accept}
                    onChange={handleChange}
                />
            </Button>
            {helperText && (
                <Typography variant="caption" color="text.secondary" sx={{display: 'block', ml: 0.5, mb: 0.5}}>
                    {helperText}
                </Typography>
            )}
            {file && removable && (
                <Button
                    size="small"
                    variant="text"
                    color="error"
                    fullWidth
                    onClick={() => onFileChange(null)}>
                    Remove File
                </Button>
            )}
        </Box>
    );
}
