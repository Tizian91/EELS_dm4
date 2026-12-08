import hyperspy.api as hs
import numpy as np
import dill
import pandas as pd
import matplotlib.pyplot as plt
import os


class EELSAnalysis:
    def __init__(self, 
                 name,
                 file_path_ll:str = None,
                 file_path_hl:str = None,                  
                 plot_data:bool = False):
        
        self.name = name

        if file_path_ll != None:   
            self.signal_ll = hs.load(file_path_ll)

        if file_path_hl != None:
            self.signal_hl = hs.load(file_path_hl)

        self.results = {}

        if plot_data and hasattr(self, 'signal_ll'):
            self.signal_ll.plot()
        elif plot_data and hasattr(self, 'signal_hl'):
            self.signal_hl.plot()

    def prepare_data(self, 
                     start = -5.,
                     stop = 5., 
                     plot_data = False,
                     mean_free_path:float=None):
        """Nullpunkt-Korrektur und Dickenbestimmung am Original."""
        for _ in range(2):

            self.signal_ll.align_zero_loss_peak(subpixel=True, 
                                            interpolate=True,
                                            crop = True,
                                            signal_range = [start,stop])
        
        
        self.signal_zlp = self.signal_ll.isig[start:stop]
    
        if plot_data:
            self.signal_zlp.plot()
    
            
        # Relative Dicke berechnen
        self.signal_t_lambda = self.signal_ll.estimate_thickness(zlp = self.signal_zlp)
        self.results['t_lambda_mean'] = self.signal_t_lambda.data.mean()

        if mean_free_path != None:
            self.signal_t = self.signal_ll.estimate_thickness(zlp = self.signal_zlp,
                                                                  mean_free_path = mean_free_path)
            self.results['t_mean'] = self.signal_t.data.mean()
        
        if plot_data:
            self.signal_t_lambda.plot()
            self.signal_t.plot()
        
        print("t/lambda:", self.results['t_lambda_mean'])
        print("t:", self.results['t_mean'])

    def deconvolve(self, energy_range=[-5., 120.],
                   plot_data = False):
        """Führt die Fourier-Log-Dekonvolution durch."""
        # Dekonvolution auf Arbeitsbereich anwenden

        work_sig = self.signal_ll.isig[energy_range[0] : energy_range[1]]
        self.deconvolved = work_sig.fourier_log_deconvolution(zlp=self.signal_zlp, add_zlp=True,crop = True)

        if plot_data:
            self.deconvolved.plot()

    def fit_plasmon(self, fit_range=[15., 35.], start_pos=23.5,plot_data=False):
        """Führt den Lorentz-Fit am dekonvolvierten Signal aus."""
        m = self.deconvolved.create_model()
        m.set_signal_range(fit_range[0], fit_range[1])
        
        # Lorentz Komponente konfigurieren
        L1 = hs.model.components1D.Lorentzian()
        m.append(L1)
        L1.centre.value = start_pos
        L1.A.value = self.deconvolved.isig[fit_range[0]:fit_range[1]].data.max()
        
        # Fit über die ganze Map
        m.multifit()
        
        # Ergebnisse in Dictionary speichern
        self.signal_plasmon = L1.centre.as_signal()
        self.results['avg_plasmon_energy'] = self.signal_plasmon.data.mean()
        self.signal_electrondensity =  self.signal_plasmon**2 * 0.2885 
        self.results['electron_density'] = self.signal_electrondensity.data.mean()

        if plot_data:
            self.signal_plasmon.plot()
            self.signal_electrondensity.plot()
            m.plot()
        print("Durchschnittliche Plasmonenergie:", self.results['avg_plasmon_energy'])

    def print_results(self):
        if hasattr(self, 'results'):
            for key, value in self.results.items():
                print(f"{key}: {value}")   

    def save_sample(self):
        """Speichert das gesamte Objekt via dill im Ordner sample_saves."""
        # 1. Ordnernamen definieren
        folder = "sample_saves"
        
        # 2. Ordner erstellen, falls er nicht existiert
        if not os.path.exists(folder):
            os.makedirs(folder)
            print(f"Ordner '{folder}' wurde erstellt.")
        
        # 3. Dateipfad zusammenbauen
        fname = os.path.join(folder, f"{self.name}.dill")
        
        # 4. Speichern
        with open(fname, 'wb') as f:
            dill.dump(self, f)
            
        print(f"Objekt erfolgreich gespeichert unter: {fname}")

