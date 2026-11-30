import {IconButton} from "@mui/material";
import {useAuth} from "../Context/AuthContext";
import {useNavigate} from "react-router-dom";
import LogoutIcon from '@mui/icons-material/Logout';

const LogoutButton = () => {
    const {logout} = useAuth();
    const navigate = useNavigate();

    const handleLogout = () => {
        logout();
        navigate("/login");
    };

    return (
        <IconButton
            aria-label="Logout"
            title="Logout"
            sx={{backgroundColor: "black", color: "white", '&:hover': {backgroundColor: '#333'}}}
            onClick={handleLogout}>
            <LogoutIcon/>
        </IconButton>
    );
};

export default LogoutButton;
