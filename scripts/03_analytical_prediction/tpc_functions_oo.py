## Define a TPC object for analysis

import numpy as np
from scipy import optimize
import scipy
from scipy.integrate import solve_ivp, quad, dblquad
import scipy.stats, scipy.special

class tpc_functions:
    """
    object contatining functions related to thermal performance curve model of Min et al. 
    (incorporating enzymatic and physiological fitness components.)
    By default, B, CTmin, T (entry for w_TPC) is not an attribute.
    Parameters for the physiological constraints attributed and have default values.
    """
    def __init__(self, B_critical=40, Delta_B=2, CTmin_critical=0, Delta_CTmin=2, CTmax_critical=40, Delta_CTmax=0.2, num_days_per_gen=10):
        self.B_critical= B_critical
        self.Delta_B = Delta_B

        self.CTmin_critical = CTmin_critical
        self.Delta_CTmin = Delta_CTmin

        self.CTmax_critical = CTmax_critical
        self.Delta_CTmax = Delta_CTmax

        self.num_days_per_gen = num_days_per_gen
    def w_B(self, B):
        '''
        w_B fitness component constraining B, for a given value(s) of B
        '''
        return scipy.special.expit(-(B - self.B_critical) / self.Delta_B)

    def w_CTmin(self, CTmin):
        '''
        w_CTmin: fitness component constraining CTmin, for a given value(s) of CTmin
        '''
        return scipy.special.expit(-(-CTmin + self.CTmin_critical) / self.Delta_CTmin)

    def w_CTmax(self, CTmax):
        '''
        w_CTmax: fitness component constraining CTmax, for a given value(s) of CTmax.
        '''
        return scipy.special.expit(-(CTmax - self.CTmax_critical) / self.Delta_CTmax)

    def w_enzymatic(self, B, CTmin, T, squeeze=True):
        '''
        enzymatic component with given array or a value of B, CTmin, T
        '''
        CTmin_array = np.array(CTmin, ndmin=1)
        B_array = np.array(B, ndmin=1)
        T_array = np.array(T, ndmin=1)

        CTmin_grid, B_grid, T_grid = np.meshgrid(CTmin_array, B_array, T_array)
        Topt_grid = CTmin_grid + 2 / 3 * B_grid

        # Gaussian part of Deutsch et al. model
        row_left = np.exp(-(3 * (T_grid - CTmin_grid - 2 / 3 * B_grid) / B_grid) ** 2)
        
        # Parabolic part
        row_right = 1 - ((T_grid - CTmin_grid - 2 /3 * B_grid) / (1 / 3 * B_grid)) ** 2

        # Apply conditions: w_enzymatic = row_left if T < Topt, = row_right if T > Topt
        out = row_left * (T_grid <= Topt_grid) + row_right * (T_grid > Topt_grid)
        # Also, w_enzymatic cannot be negative. Replace all negative values with zeros.
        out = out * (out >= 0)
        return np.squeeze(out) if squeeze else out

    def w_TPC(self, B, CTmin, T):
        '''
        w_TPC at a given arrary or a value o B, CTmin, and T.
        '''
        CTmin_array = np.array(CTmin, ndmin=1)
        B_array = np.array(B, ndmin=1)
        T_array = np.array(T, ndmin=1)
        CTmin_grid, B_grid, T_grid = np.meshgrid(CTmin_array, B_array, T_array)
        CTmax_grid = CTmin_grid + B_grid

        w_TPC = (self.w_enzymatic(CTmin=CTmin_array, B=B_array, T=T_array, squeeze=False)
                * self.w_B(B_grid)
                * self.w_CTmin(CTmin_grid)
                * self.w_CTmax(CTmax_grid))
        return np.squeeze(w_TPC)

    def expected_w_TPC_recovery(self, B, CTmin, muT, sigmaT):
        '''
        expected value of w_TPC for a given array or value of B, CTmin, muT (mean of normal distributed T), and sigmaT (standard deivation of T).
        Using recovery model. 
        '''
        CTmin_array = np.array(CTmin, ndmin=1)
        B_array = np.array(B, ndmin=1)
        CTmin_grid, B_grid = np.meshgrid(CTmin_array, B_array)
        CTmax_grid = CTmin_grid + B_grid

        output = np.zeros(CTmin_grid.shape)
        for i in range(output.shape[0]):
            for j in range(output.shape[1]):
                CTmin = CTmin_grid[i,j]
                B = B_grid[i,j]
                CTmax = CTmax_grid[i,j]
                fun = lambda T: self.w_TPC(B=B, CTmin=CTmin, T=T) * scipy.stats.norm.pdf(T, muT, sigmaT)
                meanPn, err = scipy.integrate.quad(fun, CTmin, CTmax)
                output[i,j] = meanPn
        return np.squeeze(output)

    def optimize_expected_w_TPC_recovery(self, muT, sigmaT, CTmin0, B0):
        '''
        Given mean and standard deviation of temperature, return optimal B and CTmin, assuming that the temperature is normal-distributed.
        CTmin0 and B0 are initial guesses
        '''
        # lower bound for B (small positive value)
        B_tiny = 1e-3
        def objective(params):
            CTmin, B = params
            expected_w_TPC_recovery = self.expected_w_TPC_recovery(B = B, CTmin = CTmin, muT = muT, sigmaT = sigmaT)
            return -expected_w_TPC_recovery
        bnds = ((None, None), (B_tiny, None))
        result = optimize.minimize(objective, [CTmin0, B0], method='L-BFGS-B', bounds = bnds)
        return result.x

    def expected_w_TPC_no_recovery(self, muT, sigmaT, CTmin, B):
        '''
        Expected TPC given mean and standard deviation of temperature, assuming reproductive output per day after heat damage is zero (no-recovery model).
        The expected value is derived in the SI of the manuscript. 
        In short, it involves calculating probability that the temperature stays under lethal limit for various number of days.
        '''
        nr = self.num_days_per_gen 

        CTmin_array = np.array(CTmin, ndmin=1)
        B_array = np.array(B, ndmin=1)
        

        CTmin_grid, B_grid = np.meshgrid(CTmin_array, B_array)
        output = np.zeros(CTmin_grid.shape)
        for i in range(output.shape[0]):
            for j in range(output.shape[1]):
                CTmin = CTmin_grid[i,j]
                B = B_grid[i,j]
                CTmax = CTmin + B
                fun = lambda T: self.w_TPC(T=T, CTmin=CTmin, B=B) * scipy.stats.norm.pdf(T, muT, sigmaT)
                integral, err = scipy.integrate.quad(fun, CTmin, CTmax)
                r = scipy.stats.norm.cdf(CTmax, muT, sigmaT)
                if (1 - r) < np.finfo(np.float64).tiny:
                    C = 1
                else:
                    C = (1 - nr * r ** (nr - 1) + (-1 + nr) * r ** nr) / (nr * (1 - r)) + r ** (nr - 1)
                output[i,j] = C * integral
        return output

    def optimize_expected_w_TPC_no_recovery(self, muT, sigmaT, CTmin0, B0):
        '''
        Find optimal CTmin and B that maximize expected w_TPC using no-recovery model.
        CTmin0 and B0 are initial guess
        '''
        B_tiny = 1e-3
        def objective(params):
            CTmin, B = params
            expected_w_TPC = self.expected_w_TPC_no_recovery(muT=muT, sigmaT=sigmaT, B=B, CTmin=CTmin)
            return -expected_w_TPC
        bnds = ((None, None), (B_tiny, None))
        results = optimize.minimize(objective, [CTmin0, B0], method='L-BFGS-B', bounds=bnds)
        return results.x

    #######################################################################
    # Functions for numerically solving ivp
    # PARTIAL DERIVATIVES
    def dw_B_dB(self, B):
        '''
        return partial w_B / partial B
        '''
        return - 1 / self.Delta_B * self.w_B(B) * (1 - self.w_B(B))
    def dw_CTmin_dCTmin(self, CTmin):
        '''
        return partial w_CTmin / partial CTmin
        '''
        return 1 / self.Delta_CTmin * self.w_CTmin(CTmin) * (1 - self.w_CTmin(CTmin))
    def dw_CTmax_dB(self, CTmin, B):
        '''
        return partial w_CTmax / partial B
        '''
        CTmax = CTmin + B
        return -1 / self.Delta_CTmax * self.w_CTmax(CTmax) * (1 - self.w_CTmax(CTmax))
    
    def dw_CTmax_dCTmin(self, CTmin, B):
        '''
        return partial w_CTmax / partial CTmin
        '''
        CTmax = CTmin + B
        return -1 / self.Delta_CTmax * self.w_CTmax(CTmax) * (1 - self.w_CTmax(CTmax))
    
    def dw_enzymatic_dB(self, CTmin, B, T):
        '''
        return partial w_enzymatic / partial B
        '''
        if T <= CTmin + 2/3 * B:
            out = np.exp(-((-2 * B - 3 * CTmin + 3 * T) / B) ** 2) * 6 * (3 * T - 3 * CTmin - 2 * B) * (T - CTmin) / B ** 3
        elif T <= CTmin + B:
            out = 6 * (T - CTmin) * (3 * T - 3 * CTmin - 2 * B) / B ** 3
        else:
            out = 0
        return out

    def dw_enzymatic_dCTmin(self, CTmin, B, T):
        '''
        return partial w_enzymatic / partial CTmin
        '''

        if T <= CTmin + 2/3 * B:
            out = 6 * np.exp(-(3 * T - 3 * CTmin - 2 * B)**2/B**2) * (3 * T - 3 * CTmin - 2 * B) / B ** 2
        elif T <= CTmin + B:
            out = 6 * (3 * T - 3 * CTmin - 2 * B) / B ** 2
        else:
            out = 0
        return out

    def dw_TPC_dB(self, CTmin, B, T):
        '''
        return partial w_TPC / partial B
        '''
        CTmax = CTmin + B
        # Using product rule, pull out w_CTmin, which doesn't depend on B.
        out = (
                self.dw_enzymatic_dB(CTmin=CTmin, B=B, T=T) * self.w_B(B) * self.w_CTmax(CTmax)
                + self.w_enzymatic(CTmin=CTmin, B=B, T=T) * self.dw_B_dB(B) * self.w_CTmax(CTmax)
                + self.w_enzymatic(CTmin=CTmin, B=B, T=T) * self.w_B(B) * self.dw_CTmax_dB(CTmin=CTmin, B=B)
                ) * self.w_CTmin(CTmin)
        return out

    def dw_TPC_dCTmin(self, CTmin, B, T):
        '''
        return partial w_TPC / partial CTmin
        '''
        CTmax = CTmin + B
        # Using product rule, pull out w_B, which doesn't depend on CTmin
        out = (
                self.dw_enzymatic_dCTmin(CTmin=CTmin, B=B, T=T) * self.w_CTmin(CTmin) * self.w_CTmax(CTmax)
                + self.w_enzymatic(CTmin=CTmin, B=B, T=T) * self.dw_CTmin_dCTmin(CTmin) * self.w_CTmax(CTmax)
                + self.w_enzymatic(CTmin=CTmin, B=B, T=T) * self.w_CTmin(CTmin) * self.dw_CTmax_dCTmin(CTmin=CTmin, B=B)
                ) * self.w_B(B)
        return out

    # log-fitness selection gradients (see eq. S9)
    def _C_and_dlnC_dr(self, r):
        """C (eq. S6) and d ln C / dr, from the polynomial form (no 0/0 as r -> 1)."""
        nr = self.num_days_per_gen
        k = np.arange(nr)
        S  = np.sum(k * r ** np.clip(k - 1, 0, None))            # sum_{k=0}^{nr-1} k r^{k-1}
        dS = np.sum(k * (k - 1) * r ** np.clip(k - 2, 0, None))
        C  = (1 - r) / nr * S + r ** (nr - 1)
        dC = (-S + (1 - r) * dS) / nr + (nr - 1) * r ** max(nr - 2, 0)
        return C, dC / C

    def _scaled_moments(self, muT, sigmaT, CTmin, B):
        """E[w_TPC], dE/dCTmin, dE/dB (recovery model), all multiplied by one common
        constant so nothing underflows; their ratios are exact."""
        CTmax = CTmin + B
        lref = scipy.stats.norm.logpdf(np.clip(muT, CTmin, CTmax), muT, sigmaT)
        p = lambda T: np.exp(scipy.stats.norm.logpdf(T, muT, sigmaT) - lref)
        kw = dict(epsabs=0, epsrel=1e-10, limit=200, points=[CTmin + 2 / 3 * B])
        E  = quad(lambda T: float(self.w_TPC(B=B, CTmin=CTmin, T=T)) * p(T), CTmin, CTmax, **kw)[0]
        dC = quad(lambda T: self.dw_TPC_dCTmin(CTmin=CTmin, B=B, T=T) * p(T), CTmin, CTmax, **kw)[0]
        dB = quad(lambda T: self.dw_TPC_dB(CTmin=CTmin, B=B, T=T) * p(T), CTmin, CTmax, **kw)[0]
        # Leibniz term: the lower limit CTmin moves with CTmin (w_TPC(CTmax)=0, so no upper term)
        dC -= float(self.w_TPC(B=B, CTmin=CTmin, T=CTmin)) * p(CTmin)
        return E, dC, dB

    def dlog_expected_w_TPC_recovery(self, muT, sigmaT, CTmin, B):
        E, dC, dB = self._scaled_moments(muT, sigmaT, CTmin, B)
        if not E > 0:
            return 0.0, 0.0
        return dC / E, dB / E

    def dlog_expected_w_TPC_no_recovery(self, muT, sigmaT, CTmin, B):
        sC, sB = self.dlog_expected_w_TPC_recovery(muT, sigmaT, CTmin, B)
        CTmax = CTmin + B
        r = scipy.stats.norm.cdf(CTmax, muT, sigmaT)
        _, dlnC_dr = self._C_and_dlnC_dr(r)
        dlnC = dlnC_dr * scipy.stats.norm.pdf(CTmax, muT, sigmaT)   # dr/dCTmin = dr/dB = pdf(CTmax)
        return sC + dlnC, sB + dlnC


    def CTmin_B_traj_fixed_T(self, CTmin0, B0, T, t_end=1e9, method="BDF"):
        '''
        Using scipy's solve_ivp, find the theoretical trajectory of CTmin and B, where initial states are CTmin0, B0.
        Solving for fixed temperature case.
        '''
        def ode(t, z):
            CTmin, B = z
            x = self.dw_TPC_dCTmin(CTmin=CTmin, B=B, T=T)
            y = self.dw_TPC_dB(CTmin=CTmin, B=B, T=T)
            return [x,y]
        sol = solve_ivp(ode, [0, t_end], [CTmin0, B0], method=method, dense_output=True)
        return sol

    def expected_CTmin_B_traj_recovery(self, CTmin0, B0, muT, sigmaT, t_end=1e9, method="BDF"):
        '''
        Numerical solution to the ODE describing expected trajectory of mean CTmin, B, using recovery model.
        CTmin0 : initial value of CTmin
        B0 : initial value of B
        '''
        def ode(t, z):
            CTmin, B = z
            x, y = self.dlog_expected_w_TPC_recovery(muT=muT, sigmaT=sigmaT, CTmin=CTmin, B=B)
            return [x, y]
        sol = solve_ivp(ode, [0, t_end], [CTmin0, B0], method=method, dense_output=True)
        return sol

    def expected_CTmin_B_traj_no_recovery(self, CTmin0, B0, muT, sigmaT, t_end=1e9, method='BDF'):
        '''
        Numerical solution to the ODE describing the expected trajectory of mean CTmin, B, using no recovery model.
        CTmin0 : initial value of CTmin
        B0 : initial value of B
        '''
        def ode(t, z):
            CTmin, B = z
            x, y = self.dlog_expected_w_TPC_no_recovery(muT=muT, sigmaT=sigmaT, CTmin=CTmin, B=B)
            return [x, y]
        sol = solve_ivp(ode, [0, t_end], [CTmin0, B0], method=method, dense_output=True)
        return sol