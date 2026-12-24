import {useEffect, useState, useMemo} from 'react';
import {Box, Typography, Button, IconButton, Chip} from '@mui/material';
import {MaterialReactTable, useMaterialReactTable} from 'material-react-table';
import Sidebar from '../../Components/Sidebar.jsx'
import StoreIcon from '@mui/icons-material/Store';
import AccountModal from '../../Components/treasury/AccountModal.jsx';
import {fetchCustom, defaultErrorHandler} from "../../api/api";
import {MRT_Localization_IT} from "material-react-table/locales/it";
import {useNavigate} from "react-router-dom";
import {accountDisplayNames as names} from "../../utils/displayAttributes";
import Loader from "../../Components/Loader";
import Popup from "../../Components/Popup";
import ArrowBackIcon from "@mui/icons-material/ArrowBack";
import TransactionAdd from "../../Components/treasury/TransactionAdd";
import OpenInNewIcon from "@mui/icons-material/OpenInNew";
import CurrencyExchangeIcon from '@mui/icons-material/CurrencyExchange';
import EditIcon from "@mui/icons-material/Edit";
import RefreshIcon from "@mui/icons-material/Refresh";

export default function AccountsList() {
    const [data, setData] = useState([]);
    const [isLoading, setLoading] = useState(true);
    const [accountModalOpen, setAccountModalOpen] = useState(false);
    const navigate = useNavigate();
    const [popup, setPopup] = useState(null);
    const [selectedAccount, setSelectedAccount] = useState(null);
    const [transactionModalOpen, setTransactionModalOpen] = useState(false);

    useEffect(() => {
        refreshAccountsData();
    }, []);

    const refreshAccountsData = () => {
        setLoading(true);
        void fetchCustom("GET", '/accounts/', {
            onSuccess: (data) => setData(data),
            onError: (responseOrError) => {
                void defaultErrorHandler(responseOrError, setPopup);
                setData([]);
            },
            onFinally: () => setLoading(false)
        });
    };

    const columns = useMemo(() => [
        {accessorKey: 'id', header: names.id, size: 50},
        {
            accessorKey: 'name', header: names.name, size: 150,
            Cell: ({cell}) => (
                <Box component="span" fontWeight="bold">
                    {cell.getValue()}
                </Box>
            ),
        },
        {
            accessorKey: 'changed_by.name', header: names.changed_by, size: 150,
            Cell: ({row}) => (
                <span>
                    <Button variant="text"
                            color="primary"
                            sx={{textTransform: 'none', padding: 0, minWidth: 0}}
                            endIcon={<OpenInNewIcon fontSize="small"/>}
                            onClick={() => window.open(`/profile/${row.original.changed_by.id}`, '_blank', 'noopener,noreferrer')}>
                        {row.original.changed_by.name}
                    </Button>
                </span>
            )
        },
        {
            accessorKey: 'balance', header: names.balance, size: 100,
            Cell: ({cell}) => (
                <Box>
                    {cell.getValue() !== null ? (
                        <Chip label={`€${cell.getValue()}`} color={Number.parseFloat(cell.getValue()) < 0 ? "error" : "primary"}/>) : (
                        <Chip label="N/A" color="warning"/>)}
                </Box>
            ),
        },
        {
            accessorKey: 'status', header: names.status, size: 150,
            Cell: ({cell}) => (
                <Box sx={{}}>
                    {cell.getValue() !== null ? (
                        <Chip
                            label={cell.getValue() === 'open' ? "Aperta" : "Chiusa"}
                            color={cell.getValue() === 'open' ? "success" : "error"}/>
                    ) : (
                        <Chip label="N/A" color="warning"/>
                    )}
                </Box>
            ),
        },
        {
            accessorKey: 'visible_to_groups', header: names.visible_to_groups, size: 150,
            Cell: ({cell}) => {
                const groups = typeof cell.getValue === 'function' ? cell.getValue() : cell.getValue;
                if (!Array.isArray(groups) || groups.length === 0) {
                    return <Chip label="N/A" color="warning"/>;
                }
                return (
                    <Box sx={{display: 'flex', flexWrap: 'wrap', gap: 0.5}}>
                        {groups.map((group) => (
                            <Chip key={group.id ?? String(group)} label={group.name ?? String(group)} color="default"/>
                        ))}
                    </Box>
                );
            },
        },
        {
            header: 'Azioni',
            size: 150,
            Cell: ({row}) => (
                <Box sx={{display: 'flex', gap: 1}}>
                    <IconButton
                        color="primary"
                        aria-label={`Modifica cassa ${row.original.name}`}
                        title="Modifica Cassa"
                        onClick={() => {
                            setSelectedAccount(row.original);
                            setAccountModalOpen(true);
                        }}>
                        <EditIcon/>
                    </IconButton>
                    <IconButton
                        color="primary"
                        aria-label={`Deposita o preleva in ${row.original.name}`}
                        title="Deposita/Preleva"
                        onClick={() => {
                            setSelectedAccount(row.original);
                            setTransactionModalOpen(true);
                        }}>
                        <CurrencyExchangeIcon/>
                    </IconButton>
                </Box>
            ),
        },
    ], []);

    const table = useMaterialReactTable({
        columns,
        data,
        enablePagination: false,
        enableStickyHeader: true,
        enableStickyFooter: true,
        enableColumnFilters: false,
        enableColumnOrdering: true,
        enableGrouping: true,
        enableColumnPinning: false,
        enableFacetedValues: true,
        enableRowActions: false,
        enableRowSelection: false,
        enableRowPinning: false,
        enableExpandAll: false,
        initialState: {
            showGlobalFilter: true,
            columnPinning: {
                left: ['mrt-row-expand', 'mrt-row-select'],
                right: ['mrt-row-actions'],
            },
            columnVisibility: {
                id: false,
                name: true,
                changed_by: true,
                status: true,
                balance: true
            },
        },
        positionToolbarAlertBanner: 'bottom',
        localization: MRT_Localization_IT,
        muiTableBodyRowProps: () => ({
            sx: {cursor: 'default'},
        }),
        renderTopToolbarCustomActions: () => {
            return (
                <Box sx={{display: 'flex', flexDirection: 'row'}}>
                    <Button variant='contained' onClick={() => setAccountModalOpen(true)} sx={{width: '150px'}}>
                        Nuova Cassa
                    </Button>
                </Box>
            );
        },
    });

    const handleCloseAccountModal = (success) => {
        setAccountModalOpen(false);
        if (success) {
            setPopup({message: "Cassa creata con successo!", state: "success", id: Date.now()});
            refreshAccountsData();
        }
        setSelectedAccount(null);
    };

    const handleCloseTransactionModal = (success) => {
        setTransactionModalOpen(false);
        if (success) {
            setPopup({message: "Transazione registrata con successo!", state: "success", id: Date.now()});
            refreshAccountsData();
        }
        setSelectedAccount(null);
    }

    return (
        <Box>
            <Sidebar/>
            {accountModalOpen && <AccountModal
                open={accountModalOpen}
                onClose={handleCloseAccountModal}
                account={selectedAccount}
            />}
            <TransactionAdd
                open={transactionModalOpen}
                onClose={handleCloseTransactionModal}
                account={selectedAccount}
            />
            <Box component="main" sx={{mx: {xs: 2, sm: '5%'}, mb: 4}}>

                <Box sx={{display: 'flex', alignItems: 'center', mb: {xs: 2, sm: 4}}}>
                    <IconButton aria-label="Torna indietro" onClick={() => {
                        navigate(-1);
                    }} sx={{mr: {xs: 1, sm: 2}}}><ArrowBackIcon/></IconButton>
                    <StoreIcon aria-hidden="true" sx={{mr: {xs: 1, sm: 2}}}/>
                    <Typography variant="h4" component="h1">Lista Casse</Typography>
                    <Box sx={{flexGrow: 1}}/>
                    <IconButton onClick={refreshAccountsData}
                                aria-label="Aggiorna casse"
                                title="Aggiorna"
                                disabled={isLoading}>
                        <RefreshIcon/>
                    </IconButton>
                </Box>
                {isLoading ? <Loader/> : (<MaterialReactTable table={table}/>)}
            </Box>
            {popup && <Popup key={popup.id} message={popup.message} state={popup.state}/>}
        </Box>
    );
}
