import React, {useCallback} from 'react';
import {Link, useNavigate} from 'react-router-dom';
import {Box, Drawer, List, ListItem, ListItemIcon, ListItemText, ListItemButton, IconButton, Collapse, Typography} from '@mui/material';
import {
    Menu as MenuIcon,
    Home as HomeIcon,
    AccountBalance as AccountBalanceIcon,
    Event as EventIcon,
    Person as PersonIcon,
    Snowboarding as SnowboardingIcon,
    BabyChangingStation as BabyChangingStationIcon,
    ExpandLess,
    ExpandMore,
    Edit as EditIcon,
    FavoriteBorder as WishlistIcon,
} from "@mui/icons-material";
// import HomeRepairServiceIcon from '@mui/icons-material/HomeRepairService';
import LogoutButton from './LogoutButton';
import LegalFooter from './LegalFooter';
import {useAuth} from "../Context/AuthContext";
import {useSidebar} from "../Context/SidebarContext";


export default function Sidebar() {
    const {isDrawerOpen, toggleDrawer, closeDrawer, expandedSection, handleExpand} = useSidebar();
    const {user} = useAuth();
    const navigate = useNavigate();

    const hasPermission = (permission) => {
        return user?.permissions?.includes(permission) || false;
    };

    const hasGroup = (group) => {
        return user?.groups?.includes(group) || false;
    };

    const menuItems = [
        {text: "Home", icon: <HomeIcon/>, path: "/"},
        {text: "Tesoreria", icon: <AccountBalanceIcon/>, path: "/treasury", requiredPermission: "change_account"},
        {text: "Eventi", icon: <EventIcon/>, path: "/events"},
        {text: "Gestione Contenuti", icon: <EditIcon/>, path: "/content-manager", requiredPermission: "manage_content"},
        {text: "Wishlist", icon: <WishlistIcon/>, path: "/wishlist-submissions", requiredGroup: "Board"},
        {
            text: "Profili",
            icon: <PersonIcon/>,
            children: [
                {text: 'Erasmus', icon: <SnowboardingIcon/>, path: '/profiles/erasmus'},
                {text: 'ESNers', icon: <BabyChangingStationIcon/>, path: '/profiles/esners'},
            ],
        },
        /*{
            text: "Utils",
            icon: <HomeRepairServiceIcon/>,
            children: [
            ],
        },*/
    ].filter(item => {
        if (item.requiredPermission && !hasPermission(item.requiredPermission)) return false;
        if (item.requiredGroup && !hasGroup(item.requiredGroup)) return false;
        return true;
    });

    const handleProfileOpen = useCallback(() => {
        navigate(`/profile/${user.profile.id.toString()}`);
    }, [navigate, user?.profile?.id]);

    const handleNavClick = (e) => {
        if (e.button === 0 || e.button === 1) closeDrawer();
    };

    const drawer = (
        <Box component="nav"
             aria-label="Menu principale"
             sx={{
                 width: 250,
                 maxWidth: '85vw',
                 display: 'flex',
                 flexDirection: 'column',
                 height: '100%'
             }}
             onClick={toggleDrawer(false)}
             onKeyDown={toggleDrawer(false)}
             // onMouseLeave={() => toggleDrawer(false)()}
        >
            <List sx={{flexGrow: 1}}>
                {menuItems.map((item) => (
                    <React.Fragment key={item.text}>
                        {!item.children ? (
                            <ListItemButton component={Link}
                                            to={item.path}
                                            key={item.text}
                                            onClick={handleNavClick}
                                            onAuxClick={handleNavClick}>
                                <ListItemIcon>{item.icon}</ListItemIcon>
                                <ListItemText primary={item.text} slotProps={{primary: {style: {color: "black"},}}}/>
                            </ListItemButton>
                        ) : (
                            <React.Fragment key={item.text}>
                                <ListItemButton
                                    aria-expanded={expandedSection === item.text}
                                    onClick={(e) => {
                                        e.stopPropagation();
                                        handleExpand(item.text);
                                    }}>
                                    <ListItemIcon>{item.icon}</ListItemIcon>
                                    <ListItemText primary={item.text} slotProps={{primary: {style: {color: "black"},}}}/>
                                    {expandedSection === item.text ? <ExpandLess/> : <ExpandMore/>}
                                </ListItemButton>
                                <Collapse
                                    in={expandedSection === item.text}
                                    timeout={500}
                                    unmountOnExit
                                >
                                    <List component="div" disablePadding>
                                        {item.children?.map((child) => (
                                            <ListItemButton component={Link}
                                                            to={child.path}
                                                            key={child.text}
                                                            onClick={handleNavClick}
                                                            onAuxClick={handleNavClick}
                                                            sx={{pl: 4}}>
                                                <ListItemIcon>{child.icon}</ListItemIcon>
                                                <ListItemText primary={child.text} slotProps={{primary: {style: {color: "black"}}}}/>
                                            </ListItemButton>
                                        )) || []}
                                    </List>
                                </Collapse>
                            </React.Fragment>
                        )}
                    </React.Fragment>
                ))}
            </List>
            <Box sx={{mt: 'auto'}}>
                {user && (
                    <Box
                        sx={{
                            mb: 0.5,
                            ml: 0.5,
                            mr: 0.5,
                            px: 2,
                            py: 1.5,
                            display: 'flex',
                            alignItems: 'center',
                            borderRadius: 2,
                            background: '#f5f5f5',
                            boxShadow: 1,
                            gap: 1,
                        }}>
                        <IconButton
                            onClick={handleProfileOpen}
                            aria-label={`Profilo di ${user.profile.name} ${user.profile.surname || ''}`.trim()}
                            title="Apri il tuo profilo"
                            sx={{
                                background: '#e0e0e0',
                                mr: 0.5,
                                width: 44,
                                height: 44,
                                '&:hover': {background: '#d1c4e9'},
                            }}>
                            <PersonIcon sx={{fontSize: 28}}/>
                        </IconButton>
                        <Box sx={{flexGrow: 1, minWidth: 0}}>
                            <Typography
                                variant="subtitle1"
                                sx={{
                                    fontWeight: 600,
                                    whiteSpace: 'nowrap',
                                    overflow: 'hidden',
                                    textOverflow: 'ellipsis'
                                }}>
                                {
                                    user.profile.name.length > 10
                                        ? user.profile.name.slice(0, 10) + '...'
                                        : user.profile.name
                                }
                            </Typography>
                        </Box>
                        <LogoutButton/>
                    </Box>
                )}
                <LegalFooter compact/>
            </Box>
        </Box>
    );

    return (
        <Box sx={{display: "flex"}}>
            <IconButton edge="start"
                        color="inherit"
                        aria-label="Apri menu di navigazione"
                        aria-expanded={isDrawerOpen}
                        onClick={toggleDrawer(true)}
                        // onMouseEnter={() => toggleDrawer(true)()}
                        sx={{margin: "10px"}}>
                <MenuIcon/>
            </IconButton>
            <Drawer anchor="left"
                    open={isDrawerOpen}
                    onClose={toggleDrawer(false)}
                    transitionDuration={500}>
                {drawer}
            </Drawer>
        </Box>
    );
}
