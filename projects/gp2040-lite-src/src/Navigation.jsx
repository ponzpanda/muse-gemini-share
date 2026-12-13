import { useContext, useState } from 'react';
import { Button, Modal } from 'react-bootstrap';
import { NavLink } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { AppContext } from '../Contexts/AppContext';
import FormSelect from './FormSelect';
import { saveButtonLabels } from '../Services/Storage';
import { BUTTONS } from '../Data/Buttons';
import './Navigation.scss';
import WebApi from '../Services/WebApi';
import LanguageSelector from './LanguageSelector';

const BOOT_MODES = {
	GAMEPAD: 0,
	WEBCONFIG: 1,
	BOOTSEL: 2,
};

const Navigation = () => {
	const { buttonLabels, setButtonLabels } = useContext(AppContext);
	const { t } = useTranslation('');

	const [show, setShow] = useState(false);
	const [isRebooting, setIsRebooting] = useState(null);
	const [mobileOpen, setMobileOpen] = useState(false);

	const handleClose = () => setShow(false);
	const handleShow = () => {
		setIsRebooting(null);
		setShow(true);
	};
	const handleReboot = async (bootMode) => {
		if (isRebooting === false) {
			setShow(false);
			return;
		}
		setIsRebooting(bootMode);
		await WebApi.reboot(bootMode);
		setIsRebooting(-1);
	};

	const updateButtonLabels = (e) => {
		saveButtonLabels(e.target.value);
		setButtonLabels({ buttonLabelType: e.target.value });
	};

	const closeMobile = () => setMobileOpen(false);

	const navClass = ({ isActive }) =>
		`cielo-nav-item${isActive ? ' active' : ''}`;

	return (
		<>
			{/* モバイル用ヘッダー（デスクトップでは非表示） */}
			<div className="cielo-mobile-bar d-md-none">
				<button
					type="button"
					className="btn btn-sm btn-outline-light"
					onClick={() => setMobileOpen((prev) => !prev)}
					aria-label="メニューを開く"
				>
					☰ メニュー
				</button>
				<span className="cielo-mobile-title">gp2040-lite</span>
				<button
					type="button"
					className="btn btn-sm btn-primary"
					onClick={handleShow}
				>
					{t('Navigation:reboot-label')}
				</button>
			</div>

			{mobileOpen && (
				<div
					className="cielo-sidebar-backdrop d-md-none"
					onClick={closeMobile}
				/>
			)}

			<aside className={`cielo-sidebar${mobileOpen ? ' open' : ''}`}>
				<div className="cielo-brand">
					<div className="cielo-brand-icon" aria-hidden="true">
						🎮
					</div>
					<div>
						<div className="cielo-brand-name">gp2040-lite</div>
						<div className="cielo-brand-sub">Web Configurator</div>
					</div>
				</div>

				<nav className="cielo-nav-scroll" aria-label="メインメニュー">
					<NavLink to="/" end className={navClass} onClick={closeMobile}>
						ダッシュボード
					</NavLink>

					<div className="cielo-nav-group">設定</div>
					<NavLink to="/settings" className={navClass} onClick={closeMobile}>
						メイン設定
					</NavLink>
					<NavLink to="/pin-mapping" className={navClass} onClick={closeMobile}>
						ボタン設定
					</NavLink>
					<NavLink to="/lite-profile" className={navClass} onClick={closeMobile}>
						計測・実験
					</NavLink>
					<NavLink to="/add-ons" className={navClass} onClick={closeMobile}>
						アドオン設定
					</NavLink>

					<div className="cielo-nav-group">表示</div>
					<NavLink to="/display-config" className={navClass} onClick={closeMobile}>
						ディスプレイ設定
					</NavLink>
					<NavLink to="/led-config" className={navClass} onClick={closeMobile}>
						LED設定
					</NavLink>

					<div className="cielo-nav-group">その他</div>
					<NavLink to="/backup" className={navClass} onClick={closeMobile}>
						バックアップ・復元
					</NavLink>
					<NavLink to="/boot-mode-mapping" className={navClass} onClick={closeMobile}>
						起動モード
					</NavLink>
					<NavLink to="/peripheral-mapping" className={navClass} onClick={closeMobile}>
						周辺機器
					</NavLink>
					<NavLink
						to="/reset-settings"
						className={({ isActive }) =>
							`cielo-nav-item cielo-nav-danger${isActive ? ' active' : ''}`
						}
						onClick={closeMobile}
					>
						システム初期化
					</NavLink>
				</nav>

				<div className="cielo-sidebar-footer">
					<div className="cielo-footer-controls">
						<LanguageSelector />
						<FormSelect
							name="buttonLabels"
							className="form-select form-select-sm cielo-label-select"
							value={buttonLabels.buttonLabelType}
							onChange={updateButtonLabels}
						>
							{Object.keys(BUTTONS).map((b, i) => (
								<option
									key={`button-label-option-${i}`}
									value={BUTTONS[b].value}
								>
									{BUTTONS[b].label}
								</option>
							))}
						</FormSelect>
					</div>
					<Button
						className="cielo-reboot-btn w-100"
						onClick={handleShow}
					>
						{t('Navigation:reboot-label')} / モード切替
					</Button>
				</div>
			</aside>

			<Modal show={show} onHide={handleClose}>
				<Modal.Header closeButton>
					<Modal.Title>{t('Navigation:reboot-modal-label')}</Modal.Title>
				</Modal.Header>
				<Modal.Body>
					{isRebooting === -1
						? t('Navigation:reboot-modal-success')
						: t('Navigation:reboot-modal-body')}
				</Modal.Body>
				<Modal.Footer>
					<Button
						variant="secondary"
						onClick={() => handleReboot(BOOT_MODES.BOOTSEL)}
					>
						{isRebooting !== BOOT_MODES.BOOTSEL
							? t('Navigation:reboot-modal-button-bootsel-label')
							: isRebooting
								? t('Navigation:reboot-modal-button-progress-label')
								: t('Navigation:reboot-modal-button-success-label')}
					</Button>
					<Button
						variant="primary"
						onClick={() => handleReboot(BOOT_MODES.WEBCONFIG)}
					>
						{isRebooting !== BOOT_MODES.WEBCONFIG
							? t('Navigation:reboot-modal-button-web-config-label')
							: isRebooting
								? t('Navigation:reboot-modal-button-progress-label')
								: t('Navigation:reboot-modal-button-success-label')}
					</Button>
					<Button
						variant="success"
						onClick={() => handleReboot(BOOT_MODES.GAMEPAD)}
					>
						{isRebooting !== BOOT_MODES.GAMEPAD
							? t('Navigation:reboot-modal-button-controller-label')
							: isRebooting
								? t('Navigation:reboot-modal-button-progress-label')
								: t('Navigation:reboot-modal-button-success-label')}
					</Button>
				</Modal.Footer>
			</Modal>
		</>
	);
};

export default Navigation;
