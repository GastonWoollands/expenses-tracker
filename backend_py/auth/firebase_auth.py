"""
Firebase authentication service
"""

import asyncio
from typing import Dict, Any, Optional
import firebase_admin
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from firebase_admin import credentials, auth
from models.user import User
from services.access_service import AccessService
import logging
import os
import json

logger = logging.getLogger(__name__)

class FirebaseAuthService:
    """Firebase authentication service"""
    
    _initialized = False
    
    def __init__(self):
        self._initialize_firebase()
    
    def _initialize_firebase(self):
        """Initialize Firebase Admin SDK"""
        if FirebaseAuthService._initialized:
            return
        
        try:
            try:
                firebase_admin.get_app()
                logger.warning("Firebase Admin SDK already initialized")
                FirebaseAuthService._initialized = True
                return
            except ValueError:
                pass
            
            firebase_credentials_guita = os.getenv("FIREBASE_CREDENTIALS_GUITA")
            firebase_credentials_legacy = os.getenv("FIREBASE_CREDENTIALS")
            firebase_credentials = firebase_credentials_guita or firebase_credentials_legacy
            cred_path = os.getenv("FIREBASE_CREDENTIALS_PATH")
            
            if firebase_credentials:
                env_var_name = "FIREBASE_CREDENTIALS_GUITA" if firebase_credentials_guita else "FIREBASE_CREDENTIALS"
                try:
                    cred_dict = json.loads(firebase_credentials)
                    project_id = cred_dict.get('project_id', 'unknown')
                    cred = credentials.Certificate(cred_dict)
                    
                    if project_id != 'guita-fa387':
                        logger.error(f"Firebase project ID mismatch: expected 'guita-fa387', got '{project_id}'")
                        logger.error("Set FIREBASE_CREDENTIALS_GUITA with correct project credentials")
                except json.JSONDecodeError as e:
                    logger.error(f"Invalid JSON in {env_var_name}: {e}")
                    raise ValueError(f"Invalid JSON in {env_var_name}: {e}")
            elif cred_path:
                if not os.path.exists(cred_path):
                    raise FileNotFoundError(f"Firebase credentials file not found: {cred_path}")
                cred = credentials.Certificate(cred_path)
                # Try to read project_id from file
                try:
                    with open(cred_path, 'r') as f:
                        cred_file = json.load(f)
                        project_id = cred_file.get('project_id', 'unknown')
                        if project_id != 'guita-fa387':
                            logger.error(f"Firebase project ID mismatch: expected 'guita-fa387', got '{project_id}'")
                except Exception:
                    project_id = 'unknown'
            else:
                logger.error("FIREBASE_CREDENTIALS_GUITA not found. Set it in backend_py/.env")
                logger.warning("Falling back to ApplicationDefault (may use wrong project)")
                cred = credentials.ApplicationDefault()
                project_id = 'ApplicationDefault (unknown)'
            
            firebase_admin.initialize_app(cred)
            FirebaseAuthService._initialized = True
            
        except Exception as e:
            logger.error(f"Failed to initialize Firebase: {type(e).__name__}: {e}")
            import traceback
            logger.error(traceback.format_exc())
            raise
    
    async def verify_token(self, token: str) -> Dict[str, Any]:
        """Claims of a valid Firebase ID token. Raises if it is not valid."""
        # Synchronous, and it may download Google's certificates.
        return await asyncio.to_thread(auth.verify_id_token, token)


# Global instance
firebase_auth_service = FirebaseAuthService()

_bearer = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
) -> User:
    """
    The signed-in user. Every endpoint with personal data depends on this.

    401: the token is missing or not valid. 403 "not_invited": it is valid, but this
    account has no access. Anyone can create a Firebase account, so a valid token is not enough.
    """
    unauthorized = HTTPException(
        status.HTTP_401_UNAUTHORIZED, "Invalid authentication credentials", {"WWW-Authenticate": "Bearer"}
    )
    if not credentials:
        raise unauthorized
    try:
        claims = await firebase_auth_service.verify_token(credentials.credentials)
    except Exception as e:
        logger.warning("Rejected token: %s", type(e).__name__)
        raise unauthorized

    verified = claims.get("email_verified") is True
    user = await AccessService().sign_in(claims["uid"], claims.get("email"), verified, claims.get("name"))
    if not user:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "not_invited")
    return User(
        uid=user["id"],
        email=user["email"],
        name=user["name"],
        surname=user["surname"],
        phone_number=user["phone_number"],
        display_name=claims.get("name") or "",
        photo_url=claims.get("picture") or "",
        email_verified=verified,
        created_at=user["created_at"],
        last_sign_in=claims.get("auth_time"),
        is_admin=user["is_admin"],
    )


async def get_admin(user: User = Depends(get_current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "admin_only")
    return user
